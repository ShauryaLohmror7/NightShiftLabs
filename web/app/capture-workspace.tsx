"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { usePlatformCapture } from "./use-platform-capture"
import chaosStyles from "./chaos/chaos.module.css"
import { PlatformTrace } from "./chaos/recordings"
import { CaptureGantt } from "./schedule/capture-gantt"
import { request } from "../src/client/transport"

const sections: Record<string,{title:string;kind:RegExp;empty:string}> = {
  "/plan": {title:"Recorded plan evidence",kind:/plan|validat|revis|repair/i,empty:"The export contains no planning or validation events."},
  "/operator": {title:"Recorded operator activity",kind:/operator|form|input|pause|resum/i,empty:"The export contains no operator requests or responses."},
  "/chaos": {title:"Recorded faults and recovery",kind:/fault|recover|error|fail|retry|escalat/i,empty:"The export contains no faults or recovery events."},
  "/schedule": {title:"Recorded execution timeline",kind:/.*/,empty:"The export contains no execution events."},
  "/studio": {title:"Recorded protocol",kind:/protocol|requirement/i,empty:"The export contains no protocol intake events."},
}
export function CaptureWorkspace({path,level,id}:{path:string;level:string;id:string}) {
  const {record,error}=usePlatformCapture(level,id)
  const [protocol,setProtocol] = useState("")
  const view = sections[path]
  useEffect(()=>{
    const controller = new AbortController()
    if(path==="/studio" && Number(level)<=7) request("/api/levels/"+encodeURIComponent(level)+"/protocol", value=>{
      if(!value || typeof value!=="object" || !("protocol_text" in value) || typeof value.protocol_text!=="string") throw Error("Protocol unavailable.")
      return value.protocol_text
    },{signal:controller.signal}).then(s=>{if(!controller.signal.aborted) setProtocol(s)}).catch(()=>{})
    return ()=>controller.abort()
  },[path,level,id])
  const nativeSequences = new Set(record?.timeline.map(row=>row.sequence))
  const projected = record?.timeline.map(row=>({
    key:"controller/"+row.sequence,kind:row.kind,time:String(row.logged_at ?? row.observed_at),data:row,action:undefined,
  })) ?? []
  const canonical = record?.events.filter(e=>typeof e.payload.controller_sequence!=="number" ||
    !nativeSequences.has(e.payload.controller_sequence)).map(e=>({
    key:"event/"+e.event_id,kind:e.kind,time:e.timestamp,data:e.payload,action:e.action_id,
  })) ?? []
  const rows = [...projected,...canonical].sort((a,b)=>Date.parse(a.time)-Date.parse(b.time)).filter(e=>view.kind.test(e.kind) ||
    (path==="/operator" && "form" in e.data))
  if(path==="/chaos") return <article className={"workspace "+chaosStyles.lab}><header className={chaosStyles.header}><div><span className={chaosStyles.eyebrow}>Published workcell evidence</span><h1>ChaosLab</h1></div></header>
    {error ? <p role="alert">{error}</p> : record ? <PlatformTrace key={id} record={record} id={id} level={level}/> : <p role="status">Reading exported evidence…</p>}
    <p><Link href={"/levels/"+encodeURIComponent(level)+"/"+encodeURIComponent(id)}>Inspect complete capture</Link></p></article>
  return <article className="workspace"><p className="meta">RECORDED REPLAY · LEVEL {level}</p><h1>{view.title}</h1>
    <p>Platform run <code>{id}</code>{record?.plan_version && " · Plan " + record.plan_version}</p>
    {error ? <p role="alert">{error}</p> : !record ? <p role="status">Reading exported evidence…</p> : <>
      {protocol && <details open><summary>Published challenge protocol</summary><pre style={{whiteSpace:"pre-wrap"}}>{protocol}</pre></details>}
      {path === "/schedule" && <CaptureGantt key={id} record={record}/>}
      {rows.length ? <ol>{rows.map(e=><li key={e.key}><details>
        <summary>{e.time} · {e.kind}{e.action && " · "+e.action}</summary>
        <pre style={{whiteSpace:"pre-wrap"}}>{JSON.stringify(e.data,null,2)}</pre></details></li>)}</ol> : <p>{view.empty}</p>}
      <Link href={"/levels/"+encodeURIComponent(level)+"/"+encodeURIComponent(id)}>Inspect complete capture</Link>
    </>}
  </article>
}
