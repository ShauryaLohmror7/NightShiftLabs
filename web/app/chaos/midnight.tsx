"use client"

import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import { Activity, ArrowUpRight, FlaskConical, Zap } from "lucide-react"
import { api } from "../../src/client/api"
import { request } from "../../src/client/transport"
import { wire } from "../../src/client/wire"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { checkVersions, type StressReport } from "./scenarios"
import { FaultTrace } from "./trace"
import styles from "./chaos.module.css"

const scenarioId = "midnight-express.missing-h11"
type Receipt = { id: number; digest: string; report: StressReport; events: ExecutionEvent[] }

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("Invalid trial receipt.")
  return value as Record<string, unknown>
}

function decodeTrial(value: unknown, experiment: string, version: string): Receipt | null {
  if (value === null) return null
  const row = object(value), report = object(row.result)
  if (row.kind !== "stress_test" || row.experiment_id !== experiment || row.plan_version !== version ||
      !Number.isSafeInteger(row.evaluation_id) || report.trial_scenario !== scenarioId ||
      report.plan_version !== version || report.source !== "local_mock" || typeof report.trial_id !== "string" ||
      typeof report.protocol_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(report.protocol_sha256) ||
      !Array.isArray(report.scenarios) || report.scenarios.length !== 1 || !Array.isArray(row.events)) {
    throw Error("The trial receipt does not match this experiment and revision.")
  }
  const trial = object(report.scenarios[0])
  const scenario = wire("FaultScenario")(trial.scenario)
  const events = row.events.map(wire("ExecutionEvent"))
  const ids = events.map(e => e.event_id)
  if (scenario.scenario_id !== scenarioId || (trial.outcome !== "passed" && trial.outcome !== "failed") ||
      !Array.isArray(trial.evidence_ids) || !ids.length || new Set(ids).size !== ids.length ||
      JSON.stringify(trial.evidence_ids) !== JSON.stringify(ids) ||
      events.some((e,i) => e.plan_version !== version || e.source !== "local_mock" || e.run_id !== report.trial_id ||
        e.payload.scenario_id !== scenarioId || e.sequence !== i + 1)) throw Error("Incomplete local trial evidence.")
  return { id: row.evaluation_id as number, digest: report.protocol_sha256, events,
    report: {plan_version: version, source: "local_mock", scenarios: [{scenario, outcome: trial.outcome, evidence_ids: ids}]} }
}

function trialPath(experiment: string) {
  return "/api/experiments/" + encodeURIComponent(experiment) + "/midnight-express/missing-h11"
}

function HoldReceipt({ receipt }: { receipt: Receipt }) {
  const decision = receipt.events.findLast(e => e.kind === "trial.qc.evaluated")?.payload
  return <>
    <section className={styles.holdReceipt} aria-label="QC decision">
      <div><small>QC decision · local trial #{receipt.id}</small><h2>{decision?.status === "attention_required" ? "Operator attention required" : "Recorded decision"}</h2>
        {typeof decision?.reason === "string" && <p>{decision.reason}</p>}</div>
      <dl>{[["Mean OD","mean_od"],["Classification","classification"],["Sort destination","final_station"]].map(([label,key])=>
        <div key={key}><dt>{label}</dt><dd>{decision && decision[key] === null ? "Withheld" : String(decision?.[key] ?? "Unavailable")}</dd></div>)}</dl>
    </section>
    <FaultTrace key={receipt.id} report={receipt.report} events={receipt.events}/>
    <details className={styles.secondaryGroup}><summary>Trial provenance</summary><p>Canonical protocol SHA-256 · <code>{receipt.digest}</code></p>
      <p>Workflow function · <code>w90_midnight_express.qc.decide_qc</code></p><p>Plan version · <code>{receipt.report.plan_version}</code></p></details>
  </>
}

export function MidnightChaos({ experiment, requestedVersion }: { experiment: string; requestedVersion: string | null }) {
  const [version,setVersion] = useState("")
  const [receipt,setReceipt] = useState<Receipt | null>(null)
  const [error,setError] = useState("")
  const [busy,setBusy] = useState(false)
  const [loading,setLoading] = useState(true)
  const inflight = useRef(false)
  const query = new URLSearchParams({demo:"midnight-express",experiment})
  if (version || requestedVersion) query.set("version",version || requestedVersion!)
  useEffect(()=>{
    const controller = new AbortController()
    async function read() {
      const plans = checkVersions(await api.versions(experiment),experiment)
      const id = requestedVersion ?? plans.at(-1)?.plan_version
      if (!id || !plans.some(p=>p.plan_version===id)) throw Error("Create the Midnight Express plan in Protocol Studio to run this trial.")
      const stored = await request(trialPath(experiment)+"?"+new URLSearchParams({plan_version:id}),
        value=>decodeTrial(value,experiment,id),{signal:controller.signal})
      if (!controller.signal.aborted) {setVersion(id);setReceipt(stored)}
    }
    read().catch(e=>{if(!controller.signal.aborted)setError(String(e.message ?? e))}).finally(()=>{
      if(!controller.signal.aborted)setLoading(false)
    })
    return ()=>controller.abort()
  },[experiment,requestedVersion])

  async function run() {
    if (!version || inflight.current) return
    inflight.current = true
    setBusy(true);setError("")
    try {
      const result = await request(trialPath(experiment),value=>decodeTrial(value,experiment,version),{
        method:"POST",body:{plan_version:version}})
      if (!result) throw Error("The trial returned no receipt.")
      setReceipt(result)
    } catch (e) {setError(e instanceof Error ? e.message : "The trial service is unavailable.")}
    finally {inflight.current=false;setBusy(false)}
  }
  return <article className={`workspace ${styles.lab}`}>
    <header className={styles.header}><div><span className={styles.eyebrow}><Activity size={17}/> Midnight Express</span><h1>ChaosLab</h1></div>
      <Link href={"/lab?"+query}>Mission Control <ArrowUpRight size={14}/></Link></header>
    <section className={styles.midnightScenario}>
      <div><span className={styles.eyebrow}><FlaskConical size={15}/> Local fault trial</span><h2>Missing H11 reading</h2>
        <p>Remove H11 from a synthetic two-well reading and pass the remaining A2 value to the workflow’s quality-control function. Inspect whether it withholds sorting.</p></div>
      <div className={styles.controls}><button disabled={!version || busy} onClick={run}><Zap size={16}/>{busy ? "Running trial…" : "Inject missing H11"}</button>
        <Link href={"/studio?"+query}>Protocol Studio <ArrowUpRight size={14}/></Link></div>
    </section>
    {loading && <p role="status">Loading the saved plan and trial history…</p>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {receipt ? <HoldReceipt receipt={receipt}/> : version && <p role="status">No recorded missing-H11 trial for this plan version.</p>}
  </article>
}
