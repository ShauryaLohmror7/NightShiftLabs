"use client"

import {useEffect,useId,useMemo,useState} from "react"
import {ChartGantt,ChevronDown,Clock3} from "lucide-react"
import type {ExecutionEvent,Schedule,WorkflowPlan} from "../../src/client/contracts.generated"
import type {Observation} from "../../src/client/platform-capture"
import {api} from "../../src/client/api"
import {wire} from "../../src/client/wire"
import {captureIntervals,type GanttItem} from "./capture-gantt"
import {timeline} from "./timeline"
import css from "./workcell-gantt.module.css"

export type PlannedTiming={plan:WorkflowPlan;schedule:Schedule}
type Source=ExecutionEvent["source"]
export type WorkcellTimingProps={run:string;source:Source;version?:string;events:readonly ExecutionEvent[];native?:readonly Observation[];clock?:number;
  onObservedSelect?:(item:GanttItem)=>void; experiment?:string; planned?:PlannedTiming; start_time?:string; end_time?:string}
const noNative:readonly Observation[]=[]
const format=(ms:number)=>Number((ms/1000).toFixed(3))+" s"
const utc=(ms:number)=>new Date(ms).toISOString().slice(11,23)
const itemKey=(i:GanttItem)=>JSON.stringify([i.lane,i.start.ref,i.name,i.start.at])
const nonempty=(x:unknown):x is string=>typeof x==="string" && x.trim()!==""

// Keep only timing fields for the cumulative live chart. The separate event
// inspector retains the latest full records, including readings and snapshots.
export function liveTimingRecord(e:ExecutionEvent):ExecutionEvent|undefined{
  if(!/^(run\.|instrument\.operation\.|operator\.|local\.action_observed$|action\.skipped$|run_state$|operator_answer_accepted$|reader_measurement$|reported_result$)/.test(e.kind))return
  const payload:Record<string,unknown>={}
  for(const key of ["status","experiment_id","operation","duration_s","form_id","basis","logged_at","start_time","end_time","controller_sequence"]){
    if(key in e.payload)payload[key]=e.payload[key]
  }
  for(const key of ["form","pending_form"]){
    const value=e.payload[key]
    if(value && typeof value==="object" && "form_id" in value)payload[key]={form_id:value.form_id}
  }
  return {...e,payload}
}

function useStoredTiming(run:string,experiment:string|undefined,version:string|undefined,source:Source){
  const [saved,setSaved]=useState<{scope:string;value?:PlannedTiming;error?:string}>()
  const scope=JSON.stringify([run,experiment,version,source])
  useEffect(()=>{
    if(!experiment || !version || source!=="local_mock")return
    let current=true
    async function read(){
      const receipt=await api.runContext(run)
      if(receipt.experiment_id!==experiment || receipt.plan_version!==version || receipt.source!==source)throw Error("Run and selected plan differ.")
      const [versions,records]=await Promise.all([api.versions(experiment!),api.evaluations(experiment!,version)])
      const plan=versions.find(p=>p.experiment_id===experiment && p.plan_version===version)
      const row=records.filter(r=>r.kind==="schedule" && r.experiment_id===experiment && r.plan_version===version && r.result.basis==="estimated")
        .sort((a,b)=>b.evaluation_id-a.evaluation_id)[0]
      if(!plan || !row)return
      const schedule=wire("Schedule")(row.result)
      return schedule.plan_version===version ? {plan,schedule} : undefined
    }
    read().then(value=>{if(current)setSaved({scope,value})}).catch(()=>{if(current)setSaved({scope,error:"Saved schedule unavailable."})})
    return ()=>{current=false}
  },[scope,run,experiment,version,source])
  return saved?.scope===scope ? saved : undefined
}

function laneLabel(id:string){
  const device=id.replace(/ - Sim \d+$/i,"")
  if(/^PF400\b/i.test(device))return "PF400 rail"
  if(/^SBS 300 Robotic/i.test(device))return "Hettich SBS 300"
  if(/^Microplate Centrifuge/i.test(device))return "Agilent VSpin"
  return device
}

function groupItems(items:GanttItem[]){
  const lanes=new Map<string,{items:{item:GanttItem;row:number}[];ends:number[]}>()
  for(const item of items){
    const lane=lanes.get(item.lane) ?? {items:[],ends:[]}
    let row=lane.ends.findIndex(t=>t<=item.start.at)
    if(row<0)row=lane.ends.length
    lane.ends[row]=(item.end??item.start).at
    lane.items.push({item,row});lanes.set(item.lane,lane)
  }
  return [...lanes.entries()]
}

function estimatedItems(planned:PlannedTiming|undefined,version:string|undefined,experiment:string|undefined){
  if(!planned || !experiment || planned.plan.experiment_id!==experiment || planned.plan.plan_version!==version ||
    planned.schedule.plan_version!==version || planned.schedule.basis!=="estimated")return []
  const rows=timeline(planned.schedule,planned.plan).candidate.rows
  return rows.flatMap(({interval})=>[...new Set(interval.resources.length ? interval.resources : ["Actions"])].map(lane=>{
    const point=(s:number)=>({at:s*1000,stamp:format(s*1000),ref:interval.action_id})
    return {lane,name:interval.action_id,start:point(interval.start_s),end:point(interval.end_s)}
  })).sort((a,b)=>a.start.at-b.start.at)
}

export function useObservedTiming({run,source,version,events,native=noNative,start_time,end_time}:WorkcellTimingProps){
  return useMemo(()=>{
    const compatible=events.every(e=>e.run_id===run && e.source===source && (!version || e.plan_version===version))
    return {compatible,observed:compatible ? captureIntervals({source,events,timeline:native,start_time,end_time}) : []}
  },[run,source,version,events,native,start_time,end_time])
}

export function WorkcellGantt({run,source,version,events,native=noNative,clock,experiment,planned,observed,compatible,onObservedSelect}:WorkcellTimingProps & ReturnType<typeof useObservedTiming>){
  const cached=useStoredTiming(run,planned ? undefined : experiment,version,source)
  const [tab,setTab]=useState<"observed"|"planned">("observed")
  const [picked,setPicked]=useState("")
  const [expanded,setExpanded]=useState(true)
  const regionId=useId()
  const plan=planned ?? cached?.value
  const started=events.find(e=>e.kind==="run.started")
  const candidate=useMemo(()=>{
    const id=events.find(e=>e.kind==="run.started")?.payload.experiment_id
    if(!compatible || !nonempty(id) || (experiment && experiment!==id))return []
    try{return estimatedItems(plan,version,id)}catch{return []}
  },[compatible,events,experiment,plan,version])
  const observedExtent=useMemo(()=>{
    let from=Infinity,to=-Infinity
    for(const entry of [...events.map(e=>e.timestamp),...native.map(n=>n.observed_at)]){
      const at=Date.parse(entry)
      if(Number.isFinite(at)){from=Math.min(from,at);to=Math.max(to,at)}
    }
    return {from,to}
  },[events,native])
  const items=tab==="observed" ? observed : candidate
  const lanes=useMemo(()=>groupItems(items),[items])
  const origin=tab==="planned" ? 0 : Math.min(items[0]?.start.at ?? Infinity,observedExtent.from,clock ?? Infinity)
  const evidenceEnd=items.reduce((max,item)=>Math.max(max,(item.end??item.start).at),origin)
  const end=tab==="planned" ? evidenceEnd : Math.max(evidenceEnd,observedExtent.to,clock ?? -Infinity)
  const anchor=started ? Date.parse(started.timestamp) : undefined
  const instant=tab==="observed" ? clock : anchor!==undefined && clock!==undefined ? clock-anchor : undefined
  const range=Math.max(1,end-origin)
  const within=instant!==undefined && Number.isFinite(instant) && instant>=origin && instant<=end
  const pos=(n:number)=>Math.max(0,Math.min(100,(n-origin)*100/range))
  const selected=items.find(item=>itemKey(item)===picked)
  function pick(item:GanttItem|undefined){
    setPicked(item ? itemKey(item) : "")
    if(item && tab==="observed")onObservedSelect?.(item)
  }
  const tickLabel=(at:number)=>tab==="observed" ? utc(at).slice(0,8) : format(at)
  const completed=observed.filter(i=>i.end && i.lane!=="Platform clock" && clock!==undefined && i.end.at<=clock).length
  const total=observed.filter(i=>i.end && i.lane!=="Platform clock").length
  const clockValue=instant===undefined || !Number.isFinite(instant) ? "Unavailable" : tab==="observed" ? utc(instant)+" UTC" : format(instant)
  const actionPoints=observed.filter(i=>!i.end && i.lane!=="Run state" && i.lane!=="Controller state" && i.lane!=="Platform clock")
  return <section className={css.gantt} aria-label="Workcell Gantt">
    <div className={css.header}><div><span className={css.label}><ChartGantt size={15}/> Execution timing</span><h2>Workcell Gantt</h2></div>
      <div className={css.tools}><div className={css.switches} aria-label="Timing basis">{(["observed","planned"] as const).map(mode=>
        <button type="button" key={mode} aria-pressed={tab===mode} onClick={()=>{setTab(mode);setPicked("");setExpanded(true)}}>{mode==="observed" ? "Observed" : "Planned"}</button>)}</div>
        <button type="button" className={css.collapse} aria-expanded={expanded} aria-controls={regionId} aria-label={expanded ? "Collapse Gantt" : "Expand Gantt"} onClick={()=>setExpanded(!expanded)}><ChevronDown size={16}/></button></div></div>
    <div id={regionId} hidden={!expanded}>
    {!compatible ? <p>Run or revision identity differs across these timing records.</p> : items.length ? <>
      <div className={css.meta}><span>{tab==="planned" ? "Estimated optimization candidate" : source==="platform" ? "UniteLabs observations" : source==="local_mock" ? "Local mock observations" : "Replay observations"}</span>
        {tab==="observed" && total>0 && <span>{completed} / {total} intervals ended by playhead</span>}
        {tab==="observed" && !total && actionPoints.length>0 && <span>{actionPoints.filter(i=>clock!==undefined && i.start.at<=clock).length} / {actionPoints.length} observations by playhead</span>}
        <time aria-label="Gantt playhead" dateTime={tab==="observed" && clock!==undefined && Number.isFinite(clock) ? new Date(clock).toISOString() : undefined}><Clock3 size={13}/> {clockValue}</time></div>
      <div className={css.chart} role="region" aria-label="Timing lanes" tabIndex={0}><div className={css.axis}><b>{tab==="observed" ? "UTC" : "Elapsed"}</b>
        <div>{[0,.25,.5,.75,1].map(f=><span key={f}>{tickLabel(origin+(end-origin)*f)}</span>)}</div></div>
        {lanes.map(([key,lane])=><div key={key} className={css.row}><b title={key}>{laneLabel(key)}</b>
          <div className={css.track} style={{height:Math.max(22,lane.ends.length*14+8)}}>{lane.items.map(({item,row})=>{
            const last=item.end?.at, active=tab==="observed" && last!==undefined && clock!==undefined && item.start.at<=clock && clock<last
            return <button type="button" key={itemKey(item)} data-type={last===undefined ? "point":"span"}
              data-basis={tab} data-operator={item.lane==="Operator" || undefined} data-active={active || undefined}
              aria-pressed={picked===itemKey(item)} aria-label={item.name+" · "+item.start.stamp+" · "+item.start.ref} title={item.name+" · "+item.start.stamp}
              onClick={()=>pick(item)} style={{left:pos(item.start.at)+"%",top:5+row*14,width:last!==undefined ? Math.max(0,pos(last)-pos(item.start.at))+"%" : undefined}}/>
          })}{within && <i className={css.cursor} aria-hidden="true" style={{left:pos(instant!)+"%"}}/>}</div></div>)}</div>
      <div className={css.legend}><span><i/>{tab==="observed" ? "Matched interval" : "Estimated interval"}</span>
        {tab==="observed" && <span><i/>Observation</span>}<span><i/>Playhead</span></div>
      <details className={css.details} open={selected ? true : undefined}><summary>Inspect timing evidence</summary>
        <label>Interval or observation<select value={selected ? itemKey(selected) : ""} onChange={e=>pick(items.find(i=>itemKey(i)===e.target.value))}>
          <option value="">Select a record</option>{items.map(i=><option key={itemKey(i)} value={itemKey(i)}>{i.lane} · {i.name} · {i.start.stamp}</option>)}</select></label>
        {selected && <p><b>{selected.name}</b> · {selected.lane}<br/>{selected.start.stamp}{selected.end && " → "+selected.end.stamp+" · "+format(selected.end.at-selected.start.at)}
          <br/>{selected.start.ref}{selected.end && selected.end.ref!==selected.start.ref && " → "+selected.end.ref}</p>}</details>
    </> : <p className={css.empty}>{tab==="planned" ? cached?.error ?? "No estimated schedule is linked to this experiment and plan revision." :
      "No timestamped actions, device intervals or operator waits are available for this run."}</p>}
    </div>
  </section>
}
