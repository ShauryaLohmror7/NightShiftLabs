"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useEffect, useRef, useState, type FormEvent } from "react"
import { api } from "../../src/client/api"
import { RevisionReasonEvidence, readRevisionReason, type RevisionReason } from "../revision-reason"
import { ApiError } from "../../src/client/transport"
import exampleFault from "../../../contracts/v1/fixtures/FaultScenario.json"
import type { FaultScenario, WorkflowPlan } from "../../src/client/contracts.generated"
import { Fault, Matrix } from "./matrix"
import { checkReport, checkVersions, planHref, type StressReport } from "./scenarios"
import styles from "./chaos.module.css"

function message(error: unknown) {
  if (error instanceof ApiError && error.body && typeof error.body === "object" &&
      "message" in error.body && typeof error.body.message === "string") {
    return "HTTP " + error.status + " · " + error.body.message
  }
  return error instanceof Error ? error.message : "The local service is unavailable."
}

function Preview() {
  const [scenario, setScenario] = useState<FaultScenario>()
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let current = true
    api.fixture("FaultScenario").then(value => {
      if (current) setScenario(value)
    }).catch(cause => { if (current) setError(message(cause)) })
    return () => { current = false }
  }, [attempt])
  return <section>
    <h2>Scenario preview</h2>
    <span className={styles.source}>Contract fixture</span>
    <div className={styles.preview}><Fault scenario={scenario ?? exampleFault as FaultScenario} />
      <p>Injection site · <code>{(scenario ?? exampleFault).action_id}</code></p></div>
    {error && <><p role="alert">Showing the packaged fixture. {error}</p>
      <button onClick={() => { setError(""); setAttempt(attempt + 1) }}>Reload fixture</button></>}
    <p>Open an experiment from <Link href="/studio">Protocol Studio</Link> to test a plan and collect evidence.</p>
  </section>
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
        {plans.map(plan => <option key={plan.plan_version}>{plan.plan_version}</option>)}
      </select></label>
      <button className={styles.secondary} disabled={busy} onClick={refresh}>Refresh versions</button>
    </div>
    {!selected || !baseline ? <p role="alert">Requested version {version} is unavailable for this experiment.</p> : <>
      <section className={styles.plan}>
        <h2>{parent ? "Plan revision" : "Baseline plan"} <code>{selected.plan_version}</code></h2>
        {parent && <p>Parent version · <code>{parent}</code></p>}
        <p>{selected.reason}</p>
        {!!selected.changed_action_ids?.length && <p>Changed actions · {selected.changed_action_ids.map(id =>
          <Link className={styles.item} key={id} href={planHref(experiment, selected.plan_version, id)}>{id}</Link>)}</p>}
        {!!selected.evidence_ids?.length && <p>Plan evidence · <code>{selected.evidence_ids.join(", ")}</code></p>}
        <div className={styles.controls}>
          {parent && plans.some(plan => plan.plan_version === parent) &&
            <button disabled={busy} className={styles.secondary} onClick={() => run(parent)}>Test baseline {parent}</button>}
          <button disabled={busy} onClick={() => run(selected.plan_version)}>
            {parent ? "Test revision" : "Test baseline"} {selected.plan_version}</button>
          <Link href={planHref(experiment, selected.plan_version)}>Inspect plan</Link>
        </div>
        {parent && !plans.some(plan => plan.plan_version === parent) && <p>Parent version unavailable for testing.</p>}
      </section>
      {error && <p role="alert" className={styles.error}>{error}</p>}
      <p role="status" className={styles.status}>{error ? "" : notice}</p>
      <Matrix experiment={experiment} baseline={baseline} revised={parent ? selected.plan_version : undefined} reports={reports} />
      {selected.plan_version === plans.at(-1)?.plan_version && <form className={styles.revise} onSubmit={event => revise(event, selected.plan_version)}>
        <h2>Revise this plan</h2>
        {!!selected.evidence_ids?.length && <p>Evidence cited by this version · <code>{selected.evidence_ids.join(", ")}</code></p>}
        <label htmlFor="chaos-reason">Reason for revision</label>
        <textarea id="chaos-reason" rows={2} required value={reason} disabled={busy}
          onChange={event => setReason(event.target.value)} />
        <button disabled={busy || !reason.trim()}>Create revision from {selected.plan_version}</button>
        {suggestion?.parent === selected.plan_version && <RevisionReasonEvidence result={suggestion} value={reason} change={setReason} disabled={busy}/>}
      </form>}
    </>}
  </>
}

export function ChaosLab() {
  const query = useSearchParams()
  const experiment = query.get("experiment")
  return <article className={`workspace ${styles.lab}`}>
    <header className={styles.header}>
      <h1>ChaosLab</h1>
      <span className={styles.source}>Local mock</span>
      <p>Inject faults into a local plan simulation. Platform execution stays separate.</p>
      {experiment && <small>Experiment · <code>{experiment}</code></small>}
    </header>
    {experiment ? <Experiment key={experiment} experiment={experiment} version={query.get("version")} /> : <Preview />}
  </article>
}
