"use client"

import Link from "next/link"
import {useEffect,useState} from "react"
import type {WorkflowPlan} from "../../src/client/contracts.generated"
import {api} from "../../src/client/api"
import {errorMessage} from "../studio/errors"
import css from "./midnight-review.module.css"

export function MidnightReview({experiment,version}:{experiment:string;version:string|null}){
  const [plan,setPlan]=useState<WorkflowPlan>()
  const [error,setError]=useState("")
  const [retry,setRetry]=useState(0)
  useEffect(()=>{
    let current=true
    Promise.all([api.versions(experiment),api.midnightProtocol()]).then(([history,source])=>{
      const selected=version ? history.find(p=>p.plan_version===version) : history.at(-1)
      if(!selected || selected.experiment_id!==experiment || !selected.evidence_ids?.includes("protocol-sha256:"+source.protocol_sha256))throw Error("This experiment has no matching Midnight Express plan.")
      if(current){setPlan(selected);setError("")}
    }).catch(e=>{if(current)setError(errorMessage(e))})
    return ()=>{current=false}
  },[experiment,version,retry])
  const query=new URLSearchParams({demo:"midnight-express",experiment})
  if(plan)query.set("version",plan.plan_version)
  return <article className={"workspace "+css.page}><small>Planner · Custom protocol</small><h1>Midnight Express</h1>
    {error ? <p role="alert">{error} <button onClick={()=>setRetry(n=>n+1)}>Retry</button></p> : !plan ? <p role="status">Reading saved plan…</p> : <>
      <p>One setup confirmation, two measurements, and a conditional destination for P1.</p>
      <ol className={css.steps}>{plan.actions.map(action=><li key={action.action_id}>
        <strong>{action.operation}</strong><span>{action.form ? "Barcode and initial setup" : action.parameters?.from ? String(action.parameters?.from)+" → "+String(action.parameters?.to) :
          action.action_id==="mix" ? action.parameters?.duration_s+" s · "+action.parameters?.rpm+" rpm" : action.action_id==="read" ? "A2 + H11 · "+action.parameters?.wavelength_nm+" nm" :
          action.action_id==="classify" ? "Both wells ≤ "+action.parameters?.maximum_od_per_well+" OD to accept" : action.resources?.join(" · ") || "Measurements and transfer receipts"}
          {action.when && " · "+String(action.when.equals)}</span></li>)}</ol>
      <Link className={css.primary} href={"/chaos?"+query}>Test a missing reading in ChaosLab →</Link>
      <details><summary>Planning evidence</summary><p>{plan.reason}</p><code>{plan.plan_version}</code>
        <p>Source-linked operations describe the planned workflow. Mission Control shows execution receipts.</p></details>
    </>}
  </article>
}
