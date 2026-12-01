"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { request } from "../../src/client/transport"
import { Measurements } from "./measurements-view"

export function RecordedReport({level,id}:{level:string;id:string}) {
  type Record = {status:string; verification:string; plan_version:string; reported_result:{[key:string]:unknown}|null}
  const [record,setRecord] = useState<Record | null>(null)
  const [error,setError] = useState("")
  useEffect(() => {
    const controller = new AbortController()
    request("/api/levels/" + encodeURIComponent(level) + "/captures/" + encodeURIComponent(id), value => {
      if (!value || typeof value !== "object" || !("source" in value) || value.source !== "platform" ||
          !("level" in value) || String(value.level) !== level || !("platform_run_id" in value) || value.platform_run_id !== id ||
          !("reported_result" in value) || (value.reported_result !== null &&
            (typeof value.reported_result !== "object" || Array.isArray(value.reported_result)))) throw Error("Invalid platform recording.")
      return value as unknown as Record
    }, {signal:controller.signal}).then(value => {if (!controller.signal.aborted) setRecord(value)})
      .catch(e => {if (!controller.signal.aborted) setError(e.message)})
    return () => controller.abort()
  },[level,id])
  if (error) return <p role="alert">{error}</p>
  if (!record) return <p role="status">Reading exported evidence…</p>
  return <>
    <dl className="report-summary">
      <div><dt>Data source</dt><dd>Recorded replay · UniteLabs platform</dd></div>
      <div><dt>Execution</dt><dd>{record.status}</dd></div>
      <div><dt>Scientific verification</dt><dd>{record.verification}</dd></div>
    </dl>
    <p>Level {level} · Platform run <code>{id}</code> · Plan <code>{record.plan_version}</code></p>
    <Link href={"/lab?" + new URLSearchParams({level,capture:id})}>Replay workcell</Link>
    {record.reported_result ? <><Measurements result={record.reported_result}/>
      <details><summary>Reported RESULT</summary><pre>{JSON.stringify(record.reported_result,null,2)}</pre></details></> :
      <p>The capture contains no scientific RESULT.</p>}
  </>
}
