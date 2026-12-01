"use client"

import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import { api } from "../../src/client/api"
import type { WorkflowPlan } from "../../src/client/contracts.generated"
import { errorMessage } from "./errors"
import {Clarification} from "./clarification"
import { Requirements } from "./requirements"

type Experiment = Awaited<ReturnType<typeof api.experiment>>

export function ExperimentReview({id,planningError,onEdited}: {id:string;planningError?:string;onEdited?:(id:string)=>Promise<void>}) {
  const [experiment, setExperiment] = useState<Experiment>()
  const [plan, setPlan] = useState<WorkflowPlan>()
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState("Loading experiment…")
  const [error, setError] = useState("")
  const [retryPlan, setRetryPlan] = useState(false)
  const planning = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    let current = true
    mounted.current = true
    async function load() {
      setBusy("Loading experiment…")
      setError("")
      setRetryPlan(false)
      try {
        const record = await api.experiment(id)
        if (!current) return
        setExperiment(record)
        const versions = await api.versions(id)
        if (current) setPlan(versions.at(-1))
      } catch (cause) {
        if (current) setError(errorMessage(cause))
      } finally {
        if (current) setBusy("")
      }
    }
    void load()
    return () => { current = false; mounted.current = false }
  }, [id, reload])

  async function createPlan() {
    if (busy || planning.current || !experiment) return
    planning.current = true
    setBusy("Preparing plan…")
    setError("")
    try {
      // A lost POST response can leave a saved plan. Look it up before resubmitting.
      const saved = retryPlan ? (await api.versions(id)).at(-1) : undefined
      if (!mounted.current) return
      const result = saved ?? await api.plan(id)
      if (!mounted.current) return
      setPlan(result)
      setRetryPlan(false)
      if (!experiment.spec) setReload(count => count + 1)
    } catch (cause) {
      if (mounted.current) {
        setError(errorMessage(cause))
        setRetryPlan(true)
        // Intake may have saved the spec before the planner returned an error.
        if (!experiment.spec) {
          setBusy("Checking for extracted requirements…")
          try {
            const record = await api.experiment(id)
            if (mounted.current) setExperiment(record)
          } catch {
            // Keep the planning diagnostic visible. The requirements view offers a refresh.
          }
        }
      }
    } finally {
      planning.current = false
      if (mounted.current) setBusy("")
    }
  }

  if(experiment && !plan && onEdited && (experiment.spec?.ambiguities?.length || (planningError && experiment.spec && !/HTTP 5\d\d|unavailable|connection|fetch/i.test(planningError)))){
    return <Clarification id={id} source={experiment.protocol_text} mode={experiment.mode}
      ambiguities={experiment.spec?.ambiguities ?? []} onEdited={onEdited}/>
  }
  return <>
    {planningError && !error && !plan && !busy && <p role="alert">{planningError}</p>}
    <p role="status">{busy || (plan ? `Plan ${plan.plan_version.length > 24 ? plan.plan_version.slice(0,12)+"…" : plan.plan_version} is ready for review.` : "")}</p>
    {error && <div role="alert">
      <p>{error}</p>
      {!retryPlan && <button onClick={() => setReload(count => count + 1)}>Retry loading</button>}
    </div>}
    {experiment && <>
      <p className="studio-mode">{experiment.mode === "local_mock" ? "Local mock" : "Platform simulation"}</p>
      <p className="studio-record-key">Experiment <code>{experiment.experiment_id}</code></p>
      <div className="studio-columns">
        <section>
          <h2>Protocol requirements</h2>
          {experiment.spec ? <Requirements spec={experiment.spec} /> :
            <><p>Requirements will appear here when the planning service extracts them.</p>
              <button className="studio-secondary" disabled={!!busy}
                onClick={() => setReload(count => count + 1)}>Refresh requirements</button></>}
          <details className="studio-source">
            <summary>Submitted protocol</summary>
            <pre>{experiment.protocol_text}</pre>
          </details>
        </section>
        <section>
          <h2>Workflow plan</h2>
          {plan ? <>
            <details className="studio-source"><summary>Plan version</summary><pre>{plan.plan_version}</pre></details>
            <p>{plan.reason}</p>
            <Link className="primary" href={"/plan?" + new URLSearchParams({
              experiment: id, version: plan.plan_version, ...(plan.evidence_ids?.some(ref=>ref.startsWith("protocol-sha256:")) ? {demo:"midnight-express"} : {}),
            })}>Review plan</Link>
          </> : <button disabled={!!busy || (!!error && !retryPlan)} onClick={() => void createPlan()}>
            {retryPlan ? "Retry planning" : "Create plan"}
          </button>}
        </section>
      </div>
    </>}
    <Link href="/studio?new=1">New protocol</Link>
  </>
}
