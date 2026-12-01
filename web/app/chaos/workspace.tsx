"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useEffect, useRef, useState, type FormEvent } from "react"
import { api } from "../../src/client/api"
import { RevisionReasonEvidence, readRevisionReason, type RevisionReason } from "../revision-reason"
import { ApiError } from "../../src/client/transport"
import { Activity, ArrowUpRight, FlaskConical } from "lucide-react"
import { wire } from "../../src/client/wire"
import { FaultTrace } from "./trace"
import { Recordings } from "./recordings"
import type { ExecutionEvent, WorkflowPlan } from "../../src/client/contracts.generated"
import { Matrix } from "./matrix"
import { MidnightChaos } from "./midnight"
import { checkReport, checkVersions, planHref, type StressReport } from "./scenarios"
import styles from "./chaos.module.css"

function message(error: unknown) {
  if (error instanceof ApiError && error.body && typeof error.body === "object" &&
      "message" in error.body && typeof error.body.message === "string") {
    return "HTTP " + error.status + " · " + error.body.message
  }
  return error instanceof Error ? error.message : "The local service is unavailable."
}

function readReport(value: Record<string,unknown>, version:string):StressReport | null {
  if(value.source !== "local_mock" || value.plan_version !== version || !Array.isArray(value.scenarios)) return null
  return checkReport({source:"local_mock",plan_version:version,scenarios:value.scenarios.map(row=>{
    if(!row || !["passed","failed","blocked"].includes(row.outcome) || !Array.isArray(row.evidence_ids) ||
        !row.evidence_ids.every((id:unknown)=>typeof id === "string")) throw Error("The stored fault report is invalid.")
    return {scenario:wire("FaultScenario")(row.scenario), outcome:row.outcome, evidence_ids:row.evidence_ids}
  })},version)
}

function selectVersion(version: string) {
  const url = new URL(window.location.href)
  url.searchParams.set("version", version)
  window.history.replaceState(null, "", url)
}

function Experiment({ experiment, version }: { experiment: string; version: string | null }) {
  const [plans, setPlans] = useState<WorkflowPlan[]>()
  const [loadError, setLoadError] = useState("")
  const [reload, setReload] = useState(0)
  const [reports, setReports] = useState(new Map<string, StressReport>())
  const [historyTick,setHistoryTick] = useState(0)
  const [history,setHistory] = useState(new Map<string,{id:number;time:string}>())
  const [events,setEvents] = useState<{id:number;rows:ExecutionEvent[]}>()
  const [historyError,setHistoryError] = useState("")
  const activeVersion = version ?? plans?.at(-1)?.plan_version
  const latestTrial = activeVersion ? history.get(activeVersion) : undefined
  const activeEvaluation = latestTrial?.id
  useEffect(()=>{
    let current = true
    let timer:ReturnType<typeof setTimeout>
    function read(){api.evaluations(experiment).then(records=>{
      if(!current)return
      const versions = new Map<string,{id:number;time:string}>(), restored = new Map<string,StressReport>()
      for(const row of records.sort((a,b)=>a.evaluation_id-b.evaluation_id)) {
        if(row.kind!=="stress_test" || row.experiment_id!==experiment)continue
        const report = readReport(row.result,row.plan_version)
        if(report) {versions.set(row.plan_version,{id:row.evaluation_id,time:row.recorded_at});restored.set(row.plan_version,report)}
      }
      setHistory(versions)
      setReports(previous=>new Map([...previous,...restored]))
      setHistoryError("")
    }).catch(cause=>{if(current)setHistoryError(message(cause))}).finally(()=>{if(current)timer=setTimeout(read,15000)})}
    read()
    return ()=>{current=false;clearTimeout(timer)}
  },[experiment,historyTick,reload])
  useEffect(()=>{
    let current=true
    if(activeEvaluation!==undefined) api.evaluationEvents(experiment,activeEvaluation).then(rows=>{
      if(current)setEvents({id:activeEvaluation,rows})
    }).catch(cause=>{if(current)setHistoryError(message(cause))})
    return ()=>{current=false}
  },[experiment,activeEvaluation,historyTick])
  const [reason, setReason] = useState("")
  const [suggestion, setSuggestion] = useState<RevisionReason | null>(null)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const mounted = useRef(false)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    let current = true
    api.versions(experiment).then(values => {
      const history = checkVersions(values, experiment)
      if (current) setPlans(history)
    }).catch(cause => { if (current) setLoadError(message(cause)) })
    return () => { current = false }
  }, [experiment, reload])

  async function perform(action: () => Promise<void>, revision?: {parent: string; submitted: string}) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setSuggestion(null)
    setError("")
    setNotice("")
    try { await action() }
    catch (cause) {
      if (mounted.current) {
        setError(message(cause))
        if (revision) setSuggestion(readRevisionReason(cause, revision.parent, revision.submitted))
      }
    }
    finally {
      inFlight.current = false
      if (mounted.current) setBusy(false)
    }
  }

  function run(target: string) {
    return perform(async () => {
      setNotice("Testing " + target + " locally…")
      const report = checkReport(await api.stressTest(experiment, target), target)
      if (!mounted.current) return
      setReports(previous => new Map(previous).set(target, report))
      setHistoryTick(tick=>tick+1)
      setNotice("Received local test results for " + target + ".")
    })
  }

  function refresh() {
    setPlans(undefined)
    setLoadError("")
    setError("")
    setNotice("")
    setReload(previous => previous + 1)
  }

  function revise(event: FormEvent, parent: string) {
    event.preventDefault()
    if (!reason.trim()) return
    return perform(async () => {
      const child = await api.plan(experiment, { parent_version: parent, reason: reason.trim() })
      if (!mounted.current) return
      if (child.parent_version !== parent || child.experiment_id !== experiment ||
          plans?.some(plan => plan.plan_version === child.plan_version)) {
        throw new Error("Cannot verify the new revision. Refresh the plan list before continuing.")
      }
      setPlans(previous => [...(previous ?? []), child])
      setReason("")
      selectVersion(child.plan_version)
      setNotice("Created " + child.plan_version + ". Run its local stress test to compare outcomes.")
    }, {parent, submitted: reason.trim()})
  }

  if (loadError) return <><p role="alert">{loadError}</p><button onClick={refresh}>Reload versions</button></>
  if (!plans) return <p role="status">Loading plan versions…</p>
  if (!plans.length) return <><h2>No plan versions</h2><p><Link href={"/studio?" + new URLSearchParams({ experiment })}>
    Open this experiment in Protocol Studio</Link> to prepare a plan.</p><button onClick={refresh}>Refresh versions</button></>
  const selected = version ? plans.find(plan => plan.plan_version === version) : plans.at(-1)
  const parent = selected?.parent_version
  const baseline = parent ?? selected?.plan_version
  return <>
    <div className={styles.controls}>
      <label>Plan version <select value={selected?.plan_version ?? ""} disabled={busy} onChange={event => {
        selectVersion(event.target.value)
        setReason(""); setNotice(""); setError(""); setSuggestion(null)
      }}>
        {!selected && <option value="" disabled>Choose an available version</option>}
        {plans.map(plan => <option key={plan.plan_version} value={plan.plan_version} title={plan.plan_version}>{short(plan.plan_version)}</option>)}
      </select></label>
      <button className={styles.secondary} disabled={busy} onClick={refresh}>Refresh versions</button>
    </div>
    {!selected || !baseline ? <p role="alert">Requested version {version} is unavailable for this experiment.</p> : <>
      {reports.has(selected.plan_version) && <FaultTrace key={selected.plan_version} report={reports.get(selected.plan_version)!}
        events={events && events.id===activeEvaluation ? events.rows : []}/>}
      {latestTrial && <small className={styles.receipt}>Latest completed stress test · #{latestTrial.id} · <time dateTime={latestTrial.time}>{latestTrial.time}</time></small>}
      {historyError && <p role="status">Saved trial evidence · {historyError}</p>}
      <section className={styles.plan}>
        <h2>{parent ? "Plan revision" : "Baseline plan"} <code title={selected.plan_version}>{short(selected.plan_version)}</code></h2>
        {parent && <p>Parent version · <code>{parent}</code></p>}
        <p>{selected.reason}</p>
        {!!selected.changed_action_ids?.length && <p>Changed actions · {selected.changed_action_ids.map(id =>
          <Link className={styles.item} key={id} href={planHref(experiment, selected.plan_version, id)}>{id}</Link>)}</p>}
        {!!selected.evidence_ids?.length && <p>Plan evidence · <code>{selected.evidence_ids.join(", ")}</code></p>}
        <div className={styles.controls}>
          {parent && plans.some(plan => plan.plan_version === parent) &&
            <button disabled={busy} className={styles.secondary} aria-label={"Test baseline "+parent} onClick={() => run(parent)}>Test baseline {short(parent)}</button>}
          <button disabled={busy} aria-label={(parent ? "Test revision " : "Test baseline ")+selected.plan_version} onClick={() => run(selected.plan_version)}>
            {parent ? "Test revision" : "Test baseline"} {short(selected.plan_version)}</button>
          <Link href={planHref(experiment, selected.plan_version)}>Inspect plan</Link>
        </div>
        {parent && !plans.some(plan => plan.plan_version === parent) && <p>Parent version unavailable for testing.</p>}
      </section>
      {error && <p role="alert" className={styles.error}>{error}</p>}
      <p role="status" className={styles.status}>{error ? "" : notice}</p>
      <details open className={styles.secondaryGroup}><summary>Compare plan revisions</summary><Matrix experiment={experiment} baseline={baseline} revised={parent ? selected.plan_version : undefined} reports={reports} /></details>
      {selected.plan_version === plans.at(-1)?.plan_version && <details open className={styles.secondaryGroup}><summary>Revise this plan</summary><form className={styles.revise} onSubmit={event => revise(event, selected.plan_version)}>
        <h2>Revise this plan</h2>
        {!!selected.evidence_ids?.length && <p>Evidence cited by this version · <code>{selected.evidence_ids.join(", ")}</code></p>}
        <label htmlFor="chaos-reason">Reason for revision</label>
        <textarea id="chaos-reason" rows={2} required value={reason} disabled={busy}
          onChange={event => setReason(event.target.value)} />
        <button disabled={busy || !reason.trim()} aria-label={"Create revision from "+selected.plan_version}>Create revision from {short(selected.plan_version)}</button>
        {suggestion?.parent === selected.plan_version && <RevisionReasonEvidence result={suggestion} value={reason} change={setReason} disabled={busy}/>}
      </form></details>}
    </>}
  </>
}

function short(value:string){return value.length>22 ? value.slice(0,14)+"…"+value.slice(-5) : value}

export function ChaosLab() {
  const query = useSearchParams()
  const experiment = query.get("experiment")
  if (query.get("demo") === "midnight-express") {
    if (!experiment) return <article className={`workspace ${styles.lab}`}>
      <header className={styles.header}><div><span className={styles.eyebrow}>Midnight Express</span><h1>ChaosLab</h1></div></header>
      <section className={styles.midnightScenario}><h2>Missing H11 reading</h2>
        <p>Prepare the experiment in Protocol Studio to test this fault against its saved plan.</p>
        <Link href="/studio?demo=midnight-express">Open Protocol Studio <ArrowUpRight size={14}/></Link>
      </section></article>
    return <MidnightChaos key={experiment + "/" + (query.get("version") ?? "")} experiment={experiment} requestedVersion={query.get("version")}/>
  }
  return <article className={`workspace ${styles.lab}`}>
    <header className={styles.header}>
      <div><span className={styles.eyebrow}><Activity size={17}/> Experiment resilience</span><h1>ChaosLab</h1></div>

      <p>{experiment ? "Run controlled fault trials against this plan and inspect how each action responds." : "Explore fault injection, recovery decisions and published workcell incidents."}</p>
      {experiment ? <small><FlaskConical size={14}/> Experiment · <code title={experiment}>{short(experiment)}</code></small> : <Link href="/studio">Protocol Studio <ArrowUpRight size={14}/></Link>}
    </header>
    {experiment ? <Experiment key={experiment} experiment={experiment} version={query.get("version")} /> : <Recordings />}
  </article>
}
