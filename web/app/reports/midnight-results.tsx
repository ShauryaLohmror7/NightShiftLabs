import type {Recording} from "../lab/recording"
import {Measurements} from "./measurements-view"

type Fields=Record<string,unknown>
const object=(v:unknown):v is Fields=>!!v && typeof v==="object"&&!Array.isArray(v)
function receipts(recording:Recording) {
  const rows=recording.timeline ?? []
  const transfers=rows.flatMap(row=>row.kind==="plate.location.observed" && row.emitted_kind==="workcell.transfer.completed" &&
    row.plate_id==="P1" && object(row.receipt) ? [{row,receipt:row.receipt}]:[])
  const cleanup=rows.filter(row=>row.kind==="workcell.inventory.completed" && row.action_id==="cleanup" && row.plate_id==="P1").at(-1)
  return {rows,transfers,cleanup}
}

export function MidnightConclusion({recording,doc}:{recording:Recording;doc:Fields}) {
  const {rows,transfers}=receipts(recording)
  const result=object(doc.reported_result)?doc.reported_result:null
  const decision=rows.filter(r=>r.kind==="midnight.qc.classified"||r.kind==="midnight.qc.withheld").at(-1)
  if(decision?.kind==="midnight.qc.withheld") return <p>Sorting was withheld. {String(decision.reason)}</p>
  const value=result ?? decision
  if(!value || !object(value.readings)) return <p>Awaiting a recorded A2/H11 quality decision.</p>
  const accepted=value.classification==="ACCEPTED",last=transfers.at(-1)?.receipt, confirmed=last?.to===value.final_station
  return <p><strong>{String(result?.plate ?? "P1")} · {String(value.classification)}.</strong> {rows.some(r=>r.kind==="instrument.measurement") ? "The reader measured" : "The workflow reported"} {String(value.readings.A2)} OD in A2 and {String(value.readings.H11)} OD in H11.
    {accepted ? " Both wells met the 0.005 OD limit." : " At least one well exceeded the 0.005 OD limit."}
    {confirmed ? " The PF400 placement receipt confirms "+last?.to+"." : " An output placement receipt is pending."}</p>
}

export function MidnightResults({recording,doc}:{recording:Recording;doc:Fields}) {
  const {rows,transfers,cleanup}=receipts(recording)
  const measurements=rows.filter(r=>r.kind==="instrument.measurement")
  const result=object(doc.reported_result)?doc.reported_result:null
  const state=cleanup && object(cleanup.resources)?cleanup.resources:null
  return <>
    {result && <dl className="report-numbers">{[["Sample barcode",result.plate],["Mean optical density",result.mean_od],["Elapsed seconds",result.elapsed_seconds]].map(([label,v])=><div key={String(label)}><dt>{String(label)}</dt><dd>{String(v)}</dd></div>)}</dl>}
    {measurements.map(row=><section key={row.sequence}><h3>Reader acquisition #{row.sequence}</h3>
      <p>Recorded {String(row.timestamp ?? row.observed_at)} · {String(row.wavelength_nm)} nm</p>
      <Measurements result={{readings:row.readings,wavelength_nm:row.wavelength_nm}}/></section>)}
    {!measurements.length && result && <><h3>Readings from the reported RESULT</h3><Measurements result={{readings:result.readings}}/></>}
    <section><h3>Plate journey</h3>{transfers.length?<ol>{transfers.map(({row,receipt})=><li key={row.sequence}>{String(receipt.from)} → {String(receipt.to)} · <time>{String(receipt.at)}</time></li>)}</ol>:<p>Awaiting a returned placement receipt.</p>}</section>
    <section><h3>Final workcell state</h3>{state?<><p>Cleanup inventory #{cleanup?.sequence} · <time>{String(cleanup?.timestamp ?? cleanup?.observed_at)}</time></p>
      <dl className="report-numbers">{[["Reader carrier","reader.carrier"],["Shaker clamp","bioshake.clamp"],["Shaker idle","bioshake.idle"],["Robot pose","robot.pose"]].map(([label,key])=><div key={key}><dt>{label}</dt><dd>{state[key]===undefined?"Unreported":String(state[key])}</dd></div>)}</dl></>:<p>Awaiting the final cleanup inventory.</p>}</section>
    {result ? <details><summary>Original RESULT line</summary><pre>{String(doc.original_result_line)}</pre></details> : <p>No RESULT has been recorded for this run.</p>}
  </>
}
