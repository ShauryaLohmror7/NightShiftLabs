"use client"

import {useEffect, useRef, useState} from "react"
import {request} from "../../src/client/transport"
import {wire} from "../../src/client/wire"
import type {ExperimentResult} from "../../src/client/contracts.generated"
import styles from "./preparation.module.css"

type Checkpoint = {sequence:number;timestamp:string;stage:string;plan_attempts:number;repairs:number;versions:string[]}
type Artifact = {sequence:number;timestamp:string;kind:string;source:string;sha256:string}
type Preparation = {preparation_id:string;experiment_id:string;created_at:string;source:"local_mock";status:string;
  stage:string|null;blocked_at:string|null;error_code:string|null;run_id:string|null;plan_attempts:number|null;repairs:number|null;
  versions:string[];checkpoints:Checkpoint[];artifacts:Artifact[];report:ExperimentResult|null}

function records(value:unknown, experiment:string):Preparation[] {
  if (!Array.isArray(value)) throw Error("Agent preparation list is unavailable.")
  return value.map(row=>{
    if (!row || row.source !== "local_mock" || row.experiment_id !== experiment || typeof row.preparation_id !== "string" ||
      !["running","completed","blocked","interrupted","invalid_evidence"].includes(row.status) ||
      !Array.isArray(row.checkpoints) || !Array.isArray(row.artifacts) || !Array.isArray(row.versions)) throw Error("Unexpected agent preparation record.")
    for (const obs of row.checkpoints) {
      if (!Number.isInteger(obs.sequence) || typeof obs.stage !== "string" || typeof obs.timestamp !== "string" ||
        !Array.isArray(obs.versions)) throw Error("Invalid preparation checkpoint.")
    }
    for (const artifact of row.artifacts) {
      if (!Number.isInteger(artifact.sequence) || !/^[0-9a-f]{64}$/.test(artifact.sha256) ||
        typeof artifact.kind !== "string" || typeof artifact.source !== "string") throw Error("Invalid archived observation.")
    }
    const report=row.report === null ? null : wire("ExperimentResult")(row.report)
    if(report && (report.source!=="local_mock" || report.experiment_id!==experiment)) throw Error("The rehearsal report belongs to another source or experiment.")
    return {...row,report}
  })
}
function clock(time:string) { return new Date(time).toLocaleTimeString(undefined,{hour12:false,timeZone:"UTC"}) }
function PreparationRecord({row}: {row:Preparation}) {
  const transitions=row.checkpoints.filter((c,i,all)=>i===0 || c.stage!==all[i-1].stage ||
    c.repairs!==all[i-1].repairs || c.plan_attempts!==all[i-1].plan_attempts || c.versions.at(-1)!==all[i-1].versions.at(-1))
  return <article className={styles.record}>
    <header><div><span className={styles.source}>Local mock · deterministic planner</span><h3>{row.stage?.replaceAll("_"," ") ?? "Awaiting first checkpoint"}</h3></div>
      <span className={styles.state} data-status={row.status}>{row.status.replaceAll("_"," ")}</span></header>
    <dl className={styles.stats}>
      <div><dt>Plan attempts</dt><dd>{row.plan_attempts ?? "—"}</dd></div><div><dt>Repairs</dt><dd>{row.repairs ?? "—"}</dd></div>
      <div><dt>Plan versions</dt><dd>{row.versions.length}</dd></div><div><dt>Evidence records</dt><dd>{row.artifacts.length}</dd></div>
    </dl>
    {row.blocked_at && <p>Blocked during <strong>{row.blocked_at}</strong>{row.error_code && <> · <code>{row.error_code}</code></>}</p>}
    {!!transitions.length && <ol className={styles.timeline} aria-label="Observed agent stages">{transitions.map(c=><li key={c.sequence}>
      <time dateTime={c.timestamp}>{clock(c.timestamp)} UTC</time><strong>{c.stage.replaceAll("_"," ")}</strong>
      <span>Attempt {c.plan_attempts} · {c.repairs} repairs</span></li>)}</ol>}
    {row.report && <details><summary>Local scientific result · {row.report.verification}</summary>
      <p>Run <code>{row.report.run_id}</code> · Plan <code>{row.report.plan_version}</code></p><pre>{JSON.stringify(row.report.result,null,2)}</pre></details>}
    <details><summary>Preparation record and evidence hashes</summary>
      <p>Preparation <code>{row.preparation_id}</code>{row.run_id && <> · Agent run <code>{row.run_id}</code></>}</p>
      {row.versions.length>0 && <p>Generated versions · {row.versions.join(" → ")}</p>}
      <ol className={styles.hashes}>{row.artifacts.map(a=><li key={a.sequence}><strong>{a.kind}</strong> · {a.source} · {clock(a.timestamp)} UTC<br/><code>{a.sha256}</code></li>)}</ol>
    </details>
  </article>
}

export function AgentPreparation({experiment}:{experiment:string}) {
  const [history,setHistory]=useState<Preparation[]>([])
  const [chosen,setChosen]=useState("")
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  const [reload,setReload]=useState(0)
  const sending=useRef(false)
  const key=useRef("")
  const url="/api/experiments/"+encodeURIComponent(experiment)+"/agent-preparations"
  useEffect(()=>{
    const controller=new AbortController()
    let timer:ReturnType<typeof setTimeout>
    async function read() {
      try {
        const rows=await request(url,v=>records(v,experiment),{signal:controller.signal})
        if(!controller.signal.aborted) {setHistory(rows);setError("")}
        if(rows.some(r=>r.status==="running") && !controller.signal.aborted) timer=setTimeout(read,1500)
      } catch(e) { if(!controller.signal.aborted) setError(e instanceof Error ? e.message : "Agent archive unavailable.") }
    }
    void read()
    return ()=>{controller.abort();clearTimeout(timer)}
  },[url,experiment,reload])
  async function prepare(){
    if (sending.current) return
    sending.current=true
    setBusy(true);setError("")
    const slot="nightshift.preparation/"+experiment
    try {
      if(!key.current) {
        try {key.current=sessionStorage.getItem(slot) || ""} catch {}
        key.current ||= crypto.randomUUID()
        try {sessionStorage.setItem(slot,key.current)} catch {}
      }
      const receipt=await request(url,(v:unknown)=>{
        if (!v || typeof v!=="object" || !("experiment_id" in v) || v.experiment_id!==experiment ||
          !("source" in v) || v.source!=="local_mock" || !("preparation_id" in v) || typeof v.preparation_id!=="string") throw Error("Preparation receipt does not match the selected experiment.")
        return v.preparation_id
      },{method:"POST",headers:{"Idempotency-Key":key.current}})
      key.current=""
      try {sessionStorage.removeItem(slot)} catch {}
      setChosen(receipt);setReload(n=>n+1)
    } catch(e){setError(e instanceof Error ? e.message : "Preparation receipt unavailable.")}
    finally {sending.current=false;setBusy(false)}
  }
  const selected=history.find(r=>r.preparation_id===chosen) ?? history[0]
  return <section className={styles.panel} aria-label="Agent preparation">
    <div className={styles.heading}><div><h2>Agent preparation</h2>
      <p>Rehearse the original protocol on the local practice reader. The agent records its own revisions, checks and scientific result.</p></div>
      <button type="button" disabled={busy || history.some(r=>r.status==="running")} onClick={prepare}>{busy ? "Requesting…" : "Rehearse with agent"}</button></div>
    {error && <p role="alert">{error} <button type="button" onClick={()=>setReload(n=>n+1)}>Refresh records</button></p>}
    {history.length>1 && <label>Preparation <select value={selected.preparation_id} onChange={e=>setChosen(e.target.value)}>
      {history.map(p=><option key={p.preparation_id} value={p.preparation_id}>{p.created_at} · {p.status}</option>)}</select></label>}
    {selected && <PreparationRecord row={selected}/>}
  </section>
}
