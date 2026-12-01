"use client"

import { WashFinding } from "../wash-finding"
import Link from "next/link"
import { Measurements } from "./measurements-view"
import { usePlatformCapture } from "../use-platform-capture"
import type { Observation } from "../../src/client/platform-capture"

function observedRead(row:Observation) {
  if(row.readings && typeof row.readings==="object" && !Array.isArray(row.readings)) return row.readings
  const wells = row.WellIds, values = row.Absorbances
  if(!Array.isArray(wells) || !Array.isArray(values) || wells.length!==values.length ||
    new Set(wells).size!==wells.length || !wells.every(w=>typeof w==="string" && /^[A-H](?:[1-9]|1[0-2])$/.test(w)) ||
    !values.every(v=>typeof v==="number" && Number.isFinite(v))) return null
  return Object.fromEntries(wells.map((w,i)=>[w,values[i]]))
}
export function RecordedReport({level,id}:{level:string;id:string}) {
  const {record,error}=usePlatformCapture(level,id)
  if (!record) return error ? <p role="alert">{error}</p> : <p role="status">Reading exported evidence…</p>
  const readerRows=record.timeline.filter(row=>row.kind==="reader_measurement")
  return <>
    {error && <p role="alert">Last refresh failed. Showing the previous export.</p>}
    <dl className="report-summary">
      <div><dt>Data source</dt><dd>Recorded replay · UniteLabs platform</dd></div>
      <div><dt>Execution</dt><dd>{record.status}</dd></div>
      <div><dt>Scientific verification</dt><dd>{record.verification}</dd></div>
    </dl>
    <p>Level {level} · Platform run <code>{id}</code>{record.plan_version && " · Plan "+record.plan_version}</p>
    <Link href={"/lab?" + new URLSearchParams({level,capture:id})}>Replay workcell</Link>
    {record.wash_check && <WashFinding value={record.wash_check}/>}
    {record.reported_result ? <><Measurements result={record.reported_result}/>
      <details><summary>Reported RESULT</summary><pre>{JSON.stringify(record.reported_result,null,2)}</pre></details></> :
      <p>The capture contains no scientific RESULT.</p>}
    {readerRows.map(row=>{
      const readings=observedRead(row)
      return <section key={row.sequence}><h2>Reader observation #{row.sequence}</h2>
        <p>Recorded {String(row.logged_at ?? row.observed_at)} · Log <code>{String(row.log_id ?? "unavailable")}</code></p>
        {readings && <Measurements result={{readings,wavelength_nm:row.wavelength_nm ?? row.Wavelength}}/>}
        <details><summary>Original reader observation</summary><pre>{JSON.stringify(row,null,2)}</pre></details>
      </section>
    })}
  </>
}
