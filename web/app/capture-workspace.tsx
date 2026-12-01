"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { wire } from "../src/client/wire"
import { request } from "../src/client/transport"
import type { ExecutionEvent } from "../src/client/contracts.generated"

const sections: Record<string,{title:string;kind:RegExp;empty:string}> = {
  "/plan": {title:"Recorded plan evidence",kind:/plan|validat|revis|repair/i,empty:"The export contains no planning or validation events."},
  "/operator": {title:"Recorded operator activity",kind:/operator|form|input|pause|resum/i,empty:"The export contains no operator requests or responses."},
  "/chaos": {title:"Recorded faults and recovery",kind:/fault|recover|error|fail|retry|escalat/i,empty:"The export contains no faults or recovery events."},
  "/schedule": {title:"Recorded execution timeline",kind:/.*/,empty:"The export contains no execution events."},
  "/studio": {title:"Recorded protocol",kind:/protocol|requirement/i,empty:"The export contains no protocol intake events."},
}
export function CaptureWorkspace({path,level,id}:{path:string;level:string;id:string}) {
  type Record = {plan:string;events:ExecutionEvent[]}
  const [record,setRecord] = useState<Record>()
  const [protocol,setProtocol] = useState("")
  const [error,setError] = useState("")
  const view = sections[path]
  useEffect(()=>{
    const controller = new AbortController()
    request("/api/levels/"+encodeURIComponent(level)+"/captures/"+encodeURIComponent(id), value=>{
      if(!value || typeof value !== "object" || !("source" in value) || value.source !== "platform" ||
        !("platform_run_id" in value) || value.platform_run_id !== id || !("events" in value) || !Array.isArray(value.events) ||
        !("plan_version" in value) || typeof value.plan_version !== "string") throw Error("Invalid platform recording.")
      return {plan:value.plan_version,events:value.events.map(wire("ExecutionEvent"))}
    },{signal:controller.signal}).then(result=>{if(!controller.signal.aborted) setRecord(result)})
      .catch(e=>{if(!controller.signal.aborted) setError(e.message)})
    if(path==="/studio" && Number(level)<=7) request("/api/levels/"+encodeURIComponent(level)+"/protocol", value=>{
      if(!value || typeof value!=="object" || !("protocol_text" in value) || typeof value.protocol_text!=="string") throw Error("Protocol unavailable.")
      return value.protocol_text
    },{signal:controller.signal}).then(s=>{if(!controller.signal.aborted) setProtocol(s)}).catch(()=>{})
    return ()=>controller.abort()
  },[path,level,id])
  const events = record?.events.filter(e=>view.kind.test(e.kind))
  return <article className="workspace"><p className="meta">RECORDED REPLAY · LEVEL {level}</p><h1>{view.title}</h1>
    <p>Platform run <code>{id}</code>{record && " · Plan " + record.plan}</p>
    {error ? <p role="alert">{error}</p> : !record ? <p role="status">Reading exported evidence…</p> : <>
      {protocol && <details open><summary>Published challenge protocol</summary><pre style={{whiteSpace:"pre-wrap"}}>{protocol}</pre></details>}
      {events?.length ? <ol>{events.map(e=><li key={e.event_id}><details>
        <summary>{e.timestamp} · {e.kind}{e.action_id && " · "+e.action_id}</summary>
        <pre style={{whiteSpace:"pre-wrap"}}>{JSON.stringify(e.payload,null,2)}</pre></details></li>)}</ol> : <p>{view.empty}</p>}
      <Link href={"/levels/"+encodeURIComponent(level)+"/"+encodeURIComponent(id)}>Inspect complete capture</Link>
    </>}
  </article>
}
