"use client"

import { useState } from "react"
import type { PlatformCapture } from "../../src/client/platform-capture"
import { selectInstrumentOperation } from "../../src/workcell/evidence"
import "./capture-gantt.css"

type Capture = {
  source?: "platform" | "local_mock" | "replay"
  events: Readonly<PlatformCapture["events"]>; timeline: Readonly<PlatformCapture["timeline"]>
  start_time?: string | null; end_time?: string | null; duration_s?: number | null
}
type Mark = { at: number; stamp: string; ref: string; sequence?: number }
export type GanttItem = { lane: string; name: string; start: Mark; end?: Mark; detail?: string; reported?: number | null }
type Fields = Record<string, unknown>
const states = new Set(["SCHEDULED","QUEUED","RUNNING","PENDING","AWAITING_INPUT","AWAITING_OPERATOR","PAUSED",
  "COMPLETED","BLOCKED","FAILED","STOPPED","CANCELLED","CRASHED"])

function mark(stamp: unknown, ref: string, sequence?: number): Mark | null {
  if (typeof stamp !== "string" || !/(?:Z|[+-]\d\d:\d\d)$/i.test(stamp)) return null
  const at = Date.parse(stamp)
  return Number.isFinite(at) ? { at, stamp, ref, sequence } : null
}
function text(value: unknown) { return typeof value === "string" && value.trim() ? value : null }
function formId(value: unknown) {
  return value && typeof value === "object" && "form_id" in value ? text(value.form_id) : null
}

export function captureIntervals(record: Capture) {
  const source=record.source ?? "platform"
  const items: GanttItem[] = []
  const pending = new Map<string, GanttItem | null>()
  function begin(key: string, item: GanttItem) {
    items.push(item)
    pending.set(key, pending.has(key) ? null : item)
  }
  function finish(key: string, item: GanttItem) {
    const earlier = pending.get(key)
    pending.delete(key)
    if (earlier && item.start.at >= earlier.start.at) {
      earlier.end = item.start
      earlier.name = item.name
      earlier.reported = item.reported
    } else items.push(item)
  }

  type Row = {kind:string;fields:Fields;sample:Mark}
  const rows: Row[]=[]
  const canonicalIds=new Map<number,string>()
  for (const event of record.events) {
    if (event.source !== source) continue
    const mapped=event.payload.controller_sequence
    if (typeof mapped==="number" && Number.isSafeInteger(mapped)) canonicalIds.set(mapped,event.event_id)
    if(source!=="platform"){
      const sample=mark(event.timestamp,event.event_id,event.sequence)
      if(sample && (/^run\.(started|blocked|completed|failed|stopped)$/.test(event.kind) || ["local.action_observed","action.skipped"].includes(event.kind))){
        const run=event.kind.startsWith("run.")
        items.push({lane:run ? "Run state" : text(event.device_id) ?? (event.payload.basis==="recomputed" ? "Computation" : "Actions"),
          name:run ? event.kind.slice(4) : text(event.payload.operation) ?? text(event.action_id) ?? event.kind,
          detail:text(event.action_id) ?? undefined,start:sample})
      }
    }
    if (!record.timeline.length) {
      const sample=mark(event.timestamp,event.event_id,event.sequence)
      if (sample) rows.push({kind:event.kind,fields:event.payload,sample})
    }
  }
  for (const row of record.timeline) {
    const ids=[text(row.log_id),canonicalIds.get(row.sequence)].filter(Boolean)
    const sample=mark(row.observed_at,ids.join(" · ") || "Controller observation",row.sequence)
    if (sample) rows.push({kind:row.kind,fields:row,sample})
  }
  let serverStart=mark(record.start_time,"Platform start_time")
  let serverEnd=mark(record.end_time,"Platform end_time")
  let previousState=""
  for (const {kind,fields,sample} of rows) {
    const state=kind==="run_state" || kind==="run.status" ? text(fields.status)?.toUpperCase() : kind
    const waiting=state==="AWAITING_INPUT" || state==="AWAITING_OPERATOR" || state==="PAUSED"
    if (state && states.has(state)) {
      if (state!==previousState) items.push({lane:"Controller state",name:state,start:sample})
      previousState=state
      serverStart??=mark(fields.start_time,"Platform start_time",sample.sequence)
      serverEnd??=mark(fields.end_time,"Platform end_time",sample.sequence)
    }
    const form=waiting ? formId(fields.form ?? fields.pending_form) : text(fields.form_id)
    if (form && (waiting || kind==="operator.requested")) {
      const key="form/"+form
      if (!pending.has(key)) begin(key,{lane:"Operator",name:"Waiting for response",detail:form,start:sample})
    } else if (form && ["operator_answer_accepted","operator.answered","resumed"].includes(kind)) {
      finish("form/"+form,{lane:"Operator",name:"Operator response",detail:form,start:sample})
    }
    if (kind==="reader_measurement" || kind==="reported_result") {
      const logged=mark(fields.logged_at,sample.ref,sample.sequence)
      items.push({lane:"Scientific evidence",name:kind==="reader_measurement"?"Reader measurement":"Reported result",
        detail:logged?"Platform log timestamp":"Controller observation",start:logged ?? sample})
    }
  }
  for (const event of record.events) {
    if (event.source!==source) continue
    const op=selectInstrumentOperation(event)
    const sample=mark(event.timestamp,event.event_id,event.sequence)
    if (!op || !sample) continue
    const key=JSON.stringify([event.run_id,event.plan_version,op.deviceId,op.actionId,op.operation])
    const item={lane:op.deviceId,name:op.operation,start:sample,detail:op.actionId ?? undefined,reported:op.durationSeconds}
    if (op.kind.endsWith(".started")) begin(key,item)
    else finish(key,{...item,name:op.operation+(op.kind.endsWith(".interrupted")?" · interrupted":"")})
  }
  if (serverStart && serverEnd && serverEnd.at>=serverStart.at) {
    items.push({lane:"Platform clock",name:"Workflow execution",start:serverStart,end:serverEnd})
  } else {
    if (serverStart) items.push({lane:"Platform clock",name:"Workflow start",start:serverStart})
    if (serverEnd) items.push({lane:"Platform clock",name:"Workflow end",start:serverEnd})
  }
  return items.sort((a,b)=>a.start.at-b.start.at || (a.start.sequence ?? 0)-(b.start.sequence ?? 0))
}

const seconds=(value:number)=>value.toLocaleString("en",{maximumFractionDigits:3})+" s"
const reference=(point:Mark)=>(point.sequence===undefined?"":"#"+point.sequence+" · ")+point.ref
const key=(item:GanttItem)=>JSON.stringify([item.lane,item.start.sequence,item.start.stamp,item.name])

export function CaptureGantt({record}:{record:Capture}) {
  const items=captureIntervals(record)
  const [picked,setPicked]=useState("")
  const selected=items.find(item=>key(item)===picked) ?? items.find(item=>item.lane==="Operator" && item.end) ?? items[0]
  if (!items.length) return <section aria-label="Recorded timing"><h2>Recorded timing</h2>
    <p>No timestamped state, instrument operation or matched operator evidence is available for this chart.</p></section>
  const origin=items[0].start.at
  const end=Math.max(...items.map(item=>(item.end ?? item.start).at))
  const scale=(value:number)=>end===origin ? 50 : 100*(value-origin)/(end-origin)
  const lanes=[...new Set(items.map(item=>item.lane))]
  const duration=record.duration_s
  return <section className="capture-gantt" aria-label="Recorded timing">
    <div className="capture-gantt-head"><h2>Recorded timing</h2><strong>Platform duration · {typeof duration==="number" &&
      Number.isFinite(duration) && duration>=0 ? seconds(duration) : "Unavailable"}</strong></div>
    <p>Dots mark individual observations. Bars join matching start and end records on a common UTC axis.
      Operator intervals run from the observed pending form to its accepted response.</p>
    <div className="capture-gantt-scroll" tabIndex={0} role="region" aria-label="Observed execution Gantt">
      <div className="capture-gantt-grid">
        <div className="capture-gantt-axis"><b>UTC</b><span>{new Date(origin).toISOString()}</span><span>{new Date(end).toISOString()}</span></div>
        {lanes.map(lane=><div key={lane} className="capture-gantt-row"><strong>{lane}</strong>
          <div className="capture-gantt-track">{items.filter(item=>item.lane===lane).map(item=><button
            key={key(item)} type="button" className={item.end ? "gantt-span" : "gantt-point"}
            data-lane={lane==="Operator"?"operator":lane==="Platform clock"?"server":"observed"}
            aria-label={item.name+" · "+reference(item.start)} aria-pressed={key(item)===key(selected)}
            title={item.name+" · "+item.start.stamp} onClick={()=>setPicked(key(item))}
            style={{left:scale(item.start.at)+"%",width:item.end ? Math.max(0,scale(item.end.at)-scale(item.start.at))+"%" : undefined}}/>)}</div>
        </div>)}
      </div>
    </div>
    <div className="capture-gantt-detail">
      <label>Evidence interval or observation <select value={key(selected)} onChange={event=>setPicked(event.target.value)}>
        {items.map(item=><option key={key(item)} value={key(item)}>{item.lane} · {item.name} · {reference(item.start)}</option>)}
      </select></label>
      <p><strong>{selected.name}</strong>{selected.detail && <> · <code>{selected.detail}</code></>}</p>
      <p><time dateTime={selected.start.stamp}>{selected.start.stamp}</time> · {reference(selected.start)}</p>
      {selected.end && <p><time dateTime={selected.end.stamp}>{selected.end.stamp}</time> · {reference(selected.end)}
        <br/>{selected.lane==="Platform clock"?"Platform elapsed time":"Time between records"} · {seconds((selected.end.at-selected.start.at)/1000)}</p>}
      {typeof selected.reported==="number" && <p>Instrument-reported duration · {seconds(selected.reported)}</p>}
    </div>
  </section>
}
