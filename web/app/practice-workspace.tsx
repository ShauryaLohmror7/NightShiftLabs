"use client"

import dynamic from "next/dynamic"
import { useEffect, useState } from "react"
import { readPractice, type Practice } from "../src/client/practice"
import { FaultTrace } from "./chaos/trace"
import { Requirements } from "./studio/requirements"
import { ActionDetails, Issues, RevisionDiff } from "./plan/details"
import { ScheduleChart } from "./schedule/schedule-chart"
import { timeline } from "./schedule/timeline"

import styles from "./practice.module.css"
import "./plan/plan.css"
import "./reports/report.css"
import "./schedule/schedule.css"

const Graph = dynamic(() => import("./plan/graph"), {ssr:false})
const Playback = dynamic(() => import("./lab/monitor").then(module => module.Playback), {ssr:false})
const Measurements = dynamic(() => import("./reports/measurements-view").then(module => module.Measurements))
const titles: Record<string,string> = {"/studio":"Protocol Studio", "/plan":"Planner", "/chaos":"ChaosLab",
  "/schedule":"Optimizer", "/lab":"Mission Control", "/operator":"Operator Console", "/reports":"Results"}

function Receipts({data}:{data:Practice}) {
  return <section><h2>Provider receipts</h2><p>{data.provider} · {data.metrics.tokens_used.toLocaleString("en-US")} tokens</p>
    <div className={styles.receipts}>{data.receipts.map(row => <article key={row.response_id}>
      <h3>{row.stage}</h3><p>{row.response_model} · {row.response_status}</p>
      <code>{row.response_id}</code><p><time>{row.at}</time> · {row.input_tokens} input / {row.output_tokens} output tokens</p>
    </article>)}</div></section>
}
function Planner({data}:{data:Practice}) {
  const [index,setIndex] = useState(0)
  const [action,setAction] = useState("")
  const plan = data.plans[index]
  const origin = data.origins.find(o => o.plan_version === plan.plan_version)
  const checks = data.validations.filter(v => v.result.plan_version === plan.plan_version)
  const issues = checks.flatMap(v => v.result.issues)
  const selected = plan.actions.find(a => a.action_id === action) ?? plan.actions[0]
  return <div className="plan-review"><h2>Plan revisions</h2>
    <div className={styles.buttons}>{data.plans.map((p,i) => <button key={p.plan_version}
      aria-pressed={i===index} onClick={() => {setIndex(i);setAction("")}}>Revision {i+1} · {data.validations.find(v => v.result.plan_version === p.plan_version)?.result.status}</button>)}</div>
    <p>{plan.reason}</p><small>Origin <code>{origin?.origin}</code>{origin?.response_id && <> · <code>{origin.response_id}</code></>}</small>
    <div className="plan-grid"><Graph plan={plan} issues={issues} selected={selected?.action_id} inspect={setAction}/>
      {selected && <ActionDetails action={selected}/>}</div>
    <h3>Validation</h3>{checks.map(({scheduled,result}) => <section key={String(scheduled)}>
      <p>{scheduled ? "Scheduled validation" : "Plan validation"} · <strong>{result.status}</strong></p>
      {!!result.issues.length && <Issues issues={result.issues} plan={plan} inspect={setAction}/>}</section>)}
    {plan.parent_version && <details><summary>Inspect revision changes</summary><RevisionDiff plan={plan} parent={data.plans.find(p=>p.plan_version===plan.parent_version)}/></details>}
    <Receipts data={data}/></div>
}
function Recovery({data,prompts=false}:{data:Practice;prompts?:boolean}) {
  const decisions = data.recovery.filter(d => !prompts || d.operator_prompt)
  return <section><h2>{prompts ? "Operator prompts from fault trials" : "Recovery decisions"}</h2>
    <div className={styles.receipts}>{decisions.map(d => <article key={d.evidence_ids.join("/")}>
      <h3>{d.response} · {d.action_id}</h3><p>{d.reason}</p>
      {prompts && <blockquote>{d.operator_prompt}</blockquote>}
      <details><summary>Trial evidence</summary>{d.evidence_ids.map(id=><p key={id}><code>{id}</code></p>)}</details>
    </article>)}</div></section>
}
function Twin({data}:{data:Practice}) {
  const [which,setWhich] = useState<"execution"|"rehearsal">("execution")
  const run = data[which]
  const matched=data.plans.find(p=>p.experiment_id===data.spec.experiment_id && p.plan_version===run.plan_version)
  const planned=matched && data.schedule.plan_version===run.plan_version ? {plan:matched,schedule:data.schedule} : undefined
  return <><div className={styles.buttons}>{(["execution","rehearsal"] as const).map(key =>
    <button aria-pressed={key===which} onClick={()=>setWhich(key)} key={key}>{key==="execution"?"Execution":"Rehearsal"} · {data[key].events.length} events</button>)}</div>
    <Playback key={run.run_id} planned={planned} recording={{run:run.run_id,source:"local_mock",events:run.events,status:run.status}}/></>
}
function Content({path,data}:{path:string;data:Practice}) {
  switch(path) {
    case "/studio": return <><h2>Submitted protocol</h2><blockquote>{data.spec.protocol_text}</blockquote>
      <h2>Extracted requirements</h2><Requirements spec={data.spec}/><Receipts data={data}/></>
    case "/plan": return <Planner data={data}/>
    case "/chaos": return <><FaultTrace report={data.stress} events={data.trial_events} mode="recording"/>
      <Recovery data={data}/><p>Scientific verification of fault trials · {data.fault_verification}</p></>
    case "/schedule": {
      const plan = data.plans.find(p=>p.plan_version === data.schedule.plan_version)!
      return <div className="schedule-desk"><ScheduleChart data={{plan,schedule:data.schedule,chart:timeline(data.schedule,plan),mode:"local_mock",fixture:false}}/>
        <p>Measured makespan · {data.makespans.measured_makespan_s === null ? "Unavailable" : data.makespans.measured_makespan_s+" s"}</p></div>
    }
    case "/lab": return <Twin data={data}/>
    case "/operator": {
      const rows = [...data.rehearsal.events,...data.execution.events].filter(e => e.kind.startsWith("operator."))
      return <><h2>Execution requests and responses</h2>{rows.length ? rows.map(e=><article key={e.event_id}><h3>{e.kind}</h3><code>{e.event_id}</code><pre>{JSON.stringify(e.payload,null,2)}</pre></article>)
        : <p>No operator requests or responses appear in the recorded rehearsal or execution.</p>}<Recovery data={data} prompts/></>
    }
    case "/reports": return <div className="science-report"><dl className="report-summary">
      <div><dt>Recorded execution</dt><dd>{data.report.run_status}</dd></div><div><dt>Scientific verification</dt><dd>{data.report.verification}</dd></div>
      {typeof data.report.result.mean === "number" && <div><dt>Mean absorbance</dt><dd>{data.report.result.mean}</dd></div>}</dl>
      <p>Local mock run <code>{data.report.run_id}</code></p><Measurements result={data.report.result}/>
      <h2>Evidence by requirement</h2>{Object.entries(data.report.evidence_by_requirement).map(([id,evidence])=>
        <details key={id}><summary>{id} · {evidence.length} events</summary>{data.execution.events.filter(e=>evidence.includes(e.event_id)).map(e=><article key={e.event_id} className={styles.citation}><strong>{e.kind}</strong><time>{e.timestamp}</time><code>{e.event_id}</code><pre>{JSON.stringify(e.payload,null,2)}</pre></article>)}</details>)}</div>
  }
}
export function PracticeWorkspace({id,path}:{id:string;path:string}) {
  const [data,setData] = useState<Practice>()
  const [error,setError] = useState("")
  useEffect(()=>{
    const controller = new AbortController()
    readPractice(id,controller.signal).then(result=>{if(!controller.signal.aborted)setData(result)})
      .catch(cause=>{if(!controller.signal.aborted)setError(cause.message)})
    return ()=>controller.abort()
  },[id])
  if(!data) return <section className="workspace"><p role={error?"alert":"status"}>{error || "Opening published practice…"}</p></section>
  return <section className={"workspace "+styles.practice} data-control={["/studio","/lab","/chaos"].includes(path) || undefined}><header>
    <p className={styles.source}>{data.title} · Recorded development practice</p><h1>{titles[path]}</h1>
    <p>Planning · {data.provider} <span aria-hidden="true">/</span> Instrument execution · local mock</p></header>
    <Content path={path} data={data}/>
    <details className={styles.ledger}><summary>Recording manifest · {data.stages.length} source records</summary>
      <p>Practice ID <code>{id}</code></p><ol>{data.stages.map(row=><li key={row.sequence}>
        <strong>#{row.sequence} {row.kind}</strong><span>{row.source} · <time>{row.timestamp}</time></span><code>SHA-256 {row.sha256}</code>
      </li>)}</ol></details></section>
}
