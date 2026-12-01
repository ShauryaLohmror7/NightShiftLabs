"use client"

import {useState} from "react"
import {Activity, ArrowDownRight, ArrowRight, Check, ChevronLeft, ChevronRight, CircleStop, Crosshair, GitBranch, ListTree, Radio, Route, ShieldCheck, TriangleAlert, Zap} from "lucide-react"
import type {ExecutionEvent} from "../../src/client/contracts.generated"
import type {StressReport} from "./scenarios"
import styles from "./trace.module.css"

export function human(value: string) {
  return value.replace(/([a-z])([A-Z])/g,"$1 $2").replace(/[._-]+/g, " ").replace(/^./, c => c.toUpperCase())
}

function text(value: unknown) {
  return typeof value === "string" && value.trim() ? value : null
}

export function TraceTime({time}: {time: string}) {
  const instant = new Date(time)
  if (!Number.isFinite(instant.getTime())) return <span>Time unavailable</span>
  return <time dateTime={time} title={time}>{instant.toISOString().slice(11, 23)} UTC</time>
}

const responses = {recover: "Recover", escalate: "Escalate to operator", stop: "Stop safely"}
type Trial = StressReport["scenarios"][number]

function evidenceFor(trial:Trial, version:string, events:ExecutionEvent[]) {
  const records = new Map(events.filter(event => event.source === "local_mock" && event.plan_version === version &&
    (!event.payload.scenario_id || event.payload.scenario_id === trial.scenario.scenario_id)).map(event => [event.event_id,event]))
  return [...new Set(trial.evidence_ids)].flatMap(id => records.has(id) ? [records.get(id)!] : [])
}

function TrialDetail({trial, events}:{trial:Trial; events:ExecutionEvent[]}) {
  const [index, setIndex] = useState(0)
  const {scenario} = trial
  const response = events.findLast(event => typeof event.payload.observed === "string")
  const command = events.map(event => text(event.payload.operation)).find(Boolean)
  const focus = events[Math.min(index, events.length-1)]
  const outcome = text(response?.payload.observed)
  return <div className={styles.detail}>
    <div className={styles.detailHeader}><div><span className={styles.kicker}>Selected fault</span><h3>{human(scenario.error)}</h3></div>
      <span className={styles.outcome} data-outcome={trial.outcome}>{trial.outcome === "passed" ? <ShieldCheck/> : <CircleStop/>}{trial.outcome}</span></div>
    <div className={styles.diagram}>
      <div className={styles.node}><span><Crosshair/> Target action</span><b>{command ? human(command) : scenario.action_id}</b></div>
      <ArrowRight className={styles.connector}/>
      <div className={styles.node} data-tone="fault"><span><Zap/> Configured fault</span><b>{human(scenario.error)}</b></div>
      <ArrowRight className={styles.connector}/>
      <div className={styles.node} data-tone="response"><span><GitBranch/> Observed response</span><b>{outcome ? human(outcome) : "Unavailable"}</b></div>
    </div>
    <div className={styles.expect}><Route size={15}/>Expected response <strong>{responses[scenario.expected_response]}</strong></div>
    {focus ? <div className={styles.timeline}>
      <div className={styles.timeHeader}><h4><Activity/> Event timeline</h4>
        <div className={styles.stepper}><button type="button" aria-label="Previous event" disabled={index === 0} onClick={()=>setIndex(index-1)}><ChevronLeft/></button>
          <span>{Math.min(index+1,events.length)} / {events.length}</span>
          <button type="button" aria-label="Next event" disabled={index >= events.length-1} onClick={()=>setIndex(index+1)}><ChevronRight/></button></div></div>
      <div className={styles.rail} aria-label="Recorded events">{events.map((event,i)=>
        <button type="button" key={event.event_id} aria-pressed={i===index} aria-label={"Inspect "+event.kind}
          onClick={()=>setIndex(i)}><i/>{human(event.kind)}</button>)}</div>
      <div key={focus.event_id} className={styles.observation}><span><Radio size={15}/><TraceTime time={focus.timestamp}/></span>
        <h4>{human(focus.kind)}</h4><p>{text(focus.payload.reason) ?? text(focus.payload.error)?.replaceAll("_"," ") ?? text(focus.payload.outcome)}</p>
        <details><summary>Event evidence</summary><code>{focus.event_id}</code><pre>{JSON.stringify(focus.payload,null,2)}</pre></details>
      </div>
    </div> : <p className={styles.empty}>The report cites {trial.evidence_ids.length} evidence IDs. Event details are unavailable.</p>}
    <details className={styles.refs}><summary>Scenario and source</summary><dl>
      <dt>Scenario</dt><dd>{scenario.scenario_id}</dd><dt>Action</dt><dd>{scenario.action_id}</dd>
      <dt>Fault source</dt><dd>{scenario.source_ref}</dd><dt>Cited evidence</dt><dd>{trial.evidence_ids.join(", ") || "None"}</dd></dl></details>
  </div>
}

export function FaultTrace({report,events,mode="local"}:{report:StressReport;events:ExecutionEvent[];mode?:"local"|"recording"}) {
  const [selection,setSelection] = useState(0)
  const current = report.scenarios[selection] ?? report.scenarios[0]
  const cases = report.scenarios.map(trial=>evidenceFor(trial,report.plan_version,events))
  const observed = new Set(cases.flat().map(event=>event.event_id)).size
  return <section className={styles.console} aria-label="Chaos Engine fault trace">
    <div className={styles.banner}><span className={styles.kicker}><Activity/> Chaos engine</span>
      <span className={styles.source}><i/>{mode==="recording" ? "Recorded local rehearsal" : "Local mock"}</span></div>
    <div className={styles.consoleHeading}><div><h2>Fault trace</h2><p>Inspect a trigger, its observed response and the underlying event record.</p></div>
      <dl className={styles.stats}><div><dt>Scenarios</dt><dd>{report.scenarios.length}</dd></div><div><dt>Observed events</dt><dd>{observed}</dd></div></dl></div>
    {current ? <div className={styles.instrument}><div className={styles.cases}><h3><ListTree/> Fault scenarios</h3>
      <label className={styles.mobileChoice}>Selected scenario<select value={report.scenarios.indexOf(current)} onChange={event=>setSelection(Number(event.target.value))}>
        {report.scenarios.map((trial,i)=><option value={i} key={i}>{human(trial.scenario.error)} · {trial.scenario.action_id}</option>)}</select></label>
      {report.scenarios.map((trial,i)=><button type="button" key={trial.scenario.scenario_id+"/"+i} className={styles.caseButton} aria-pressed={trial===current}
        onClick={()=>setSelection(i)}><span className={styles.caseIcon}>{trial.outcome==="passed"?<Check/>:<TriangleAlert/>}</span>
        <span><b>{human(trial.scenario.error)}</b><small>{trial.scenario.action_id}</small></span><ArrowDownRight className={styles.caseArrow}/></button>)}</div>
      <TrialDetail key={current.scenario.scenario_id+"/"+(current.evidence_ids[0]??"")} trial={current} events={cases[report.scenarios.indexOf(current)]}/></div> :
      <p className={styles.empty}>The selected report contains no fault trials.</p>}
  </section>
}
