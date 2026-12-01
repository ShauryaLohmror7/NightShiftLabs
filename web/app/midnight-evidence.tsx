"use client"

import Link from "next/link"
import dynamic from "next/dynamic"
import {useEffect,useState} from "react"
import {request} from "../src/client/transport"
import {decodeMidnightRecording} from "./lab/recording"
import {MidnightConclusion,MidnightResults} from "./reports/midnight-results"
import styles from "./midnight-evidence.module.css"

const Playback=dynamic(()=>import("./lab/monitor").then(m=>m.Playback))
const Viewer=dynamic(()=>import("./lab/viewer"))
type Fields=Record<string,unknown>
const object=(v:unknown):v is Fields=>!!v && typeof v==="object" && !Array.isArray(v)
const hex=(v:unknown)=>typeof v==="string" && /^[a-f0-9]{64}$/.test(v)
type Scope={experiment:string;version?:string;capture?:string}
function lookup(raw:unknown,{experiment,version,capture}:Scope) {
  if(!object(raw) || raw.demo!=="midnight-express" || raw.experiment_id!==experiment || !hex(raw.protocol_sha256) ||
     !Array.isArray(raw.captures) || (version && raw.selected_plan_version!==version && raw.selected_plan_version!==null))
    throw Error("The returned evidence belongs to a different selection.")
  if(raw.capture===null && raw.match===null) return {reason:typeof raw.reason==="string"?raw.reason:"No matching evidence."}
  const doc=raw.capture
  if(!object(doc) || !["original","protocol"].includes(String(raw.match)) || !hex(raw.workflow_revision) ||
     doc.workflow_revision!==raw.workflow_revision || doc.protocol_sha256!==raw.protocol_sha256 || !hex(doc.capture_sha256) ||
     typeof doc.platform_run_id!=="string" || (capture && doc.platform_run_id!==capture) || typeof doc.experiment_id!=="string" ||
     typeof doc.plan_version!=="string" || typeof raw.selected_plan_version!=="string" || doc.team_name!=="team-pipette" || doc.device_set!=="sim-1" ||
     (raw.match==="original")!==(doc.experiment_id===experiment) || doc.experiment_id===experiment && doc.plan_version!==raw.selected_plan_version)
    throw Error("The published capture failed the protocol or revision check.")
  return {recording:decodeMidnightRecording(doc,doc.platform_run_id,doc.experiment_id,doc.plan_version),doc,
    original:raw.match==="original",selected:raw.selected_plan_version,
    alternatives:raw.captures.flatMap(r=>object(r)&&typeof r.platform_run_id==="string"?[r.platform_run_id]:[])}
}

export function MidnightEvidence({experiment,version,capture,view}:Scope & {view:"reports"|"lab"}) {
  const [data,setData]=useState<ReturnType<typeof lookup>>()
  const [error,setError]=useState("")
  useEffect(()=>{
    const c=new AbortController()
    let timer:ReturnType<typeof setTimeout>
    const q=new URLSearchParams({experiment})
    if(version) q.set("version",version)
    if(capture) q.set("capture",capture)
    async function read() {
      try {
        const d=await request("/api/demos/midnight-express/captures?"+q,raw=>lookup(raw,{experiment,version,capture}),{signal:c.signal})
        if(c.signal.aborted) return
        setData(d);setError("")
        if(d.recording && ["completed","failed","stopped"].includes(d.recording.status ?? "")) return
      } catch(e) {if(!c.signal.aborted) setError(e instanceof Error ? e.message : "The evidence lookup failed.")}
      if(!c.signal.aborted) timer=setTimeout(read,10000)
    }
    void read()
    return ()=>{c.abort();clearTimeout(timer)}
  },[experiment,version,capture])
  const d=data?.doc,recording=data?.recording
  const link=(target:string, id?:string)=>{
    const q=new URLSearchParams({demo:"midnight-express",experiment})
    if(version) q.set("version",version)
    if(id) q.set("capture",id)
    return "/"+target+"?"+q
  }
  return <section className={styles.demo} aria-label="Midnight Express evidence">
    <header><small>Custom experiment</small><h2>Midnight Express</h2>
      {view==="reports" && d && recording && <MidnightConclusion doc={d} recording={recording}/>}<p>{d ? data.original ? "Recorded execution of this experiment" : "Recorded execution of this protocol" : "Platform execution evidence"}</p></header>
    {error && <p role="alert">{error}{d && " Showing the last validated recording."}</p>}
    {d && recording ? <>
      <p>UniteLabs · team-pipette / sim-1 · {recording.status} · Platform run <code>{recording.platformId}</code></p>
      <details><summary>Experiment and evidence identity</summary><dl className={styles.provenance}>
        <div><dt>Submitted experiment / revision</dt><dd>{experiment} / {data.selected}</dd></div>
        <div><dt>Recorded experiment / revision</dt><dd>{String(d.experiment_id)} / {String(d.plan_version)}</dd></div>
        <div><dt>Scientific verification</dt><dd>{String(d.scientific_verdict)}</dd></div>
        {[["Protocol SHA-256",d.protocol_sha256],["Approved package revision",d.workflow_revision],["Capture SHA-256",d.capture_sha256],["Controller run",d.controller_run_id]].map(([label,v])=><div key={String(label)}><dt>{String(label)}</dt><dd><code>{String(v)}</code></dd></div>)}</dl></details>
      <Link href={link(view==="lab"?"reports":"lab",recording.platformId)}>{view==="lab"?"Open scientific results":"Replay the workcell"}</Link>
      {data.alternatives && data.alternatives.length>1 && <details><summary>Matching platform runs</summary>{data.alternatives.map(id=><p key={id}><Link href={link(view,id)}>{id}</Link></p>)}</details>}
      {view==="lab" ? <Playback key={recording.platformId} recording={recording}/> : <MidnightResults doc={d} recording={recording}/>}
    </> : <><p role="status">{data?.reason ?? (!error && "Checking experiment and package provenance…")}</p>
      {data?.reason?.startsWith("No matching") && <section><h3>Protocol requirements</h3><p>Confirm the barcode, move P1 from IN_1 to the BioShake, mix for 3 s at 500 rpm, then read A2 and H11 at 492 nm. Both wells must be at or below 0.005 OD for OUT_1. A higher reading routes to OUT_2. Invalid readings withhold sorting.</p><p>The run report requires three placement receipts, elapsed time, sample barcode, mean OD and final workcell state.</p></section>}
      {view==="lab" && <Viewer/>}</>}
  </section>
}
