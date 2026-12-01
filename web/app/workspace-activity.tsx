"use client"

import { useEffect, useState } from "react"
import { api } from "../src/client/api"
import styles from "./workspace-nav.module.css"

function TrialEvidence({experiment,id}:{experiment:string;id:number}) {
  const [events,setEvents]=useState<Awaited<ReturnType<typeof api.evaluationEvents>>>()
  const [error,setError]=useState("")
  return <details onToggle={event=>{
    if(event.currentTarget.open && !events) api.evaluationEvents(experiment,id).then(setEvents).catch(e=>setError(e.message))
  }}><summary>Trial event evidence</summary>{error ? <p role="alert">{error}</p> : events ? (
    events.length ? <ul>{events.map(e=><li key={e.event_id}><strong>{e.kind}</strong> · {e.timestamp}
      <p><code>{e.event_id}</code> · {e.source}</p><pre>{JSON.stringify(e.payload,null,2)}</pre></li>)}</ul> : <p>No trial events retained.</p>
  ) : <p role="status">Reading trial events…</p>}</details>
}

export function ExperimentActivity({experiment,version}:{experiment:string;version:string}) {
  type Record = Awaited<ReturnType<typeof api.evaluations>>[number]
  const [history,setHistory] = useState<Record[]>([])
  const [error,setError] = useState("")
  useEffect(() => {
    let current = true
    async function read() {
      try { const rows = await api.evaluations(experiment,version)
        if (current) { setHistory(rows); setError("") }
      } catch(e) { if(current) setError(e instanceof Error ? e.message : "History unavailable.") }
    }
    void read()
    const timer = window.setInterval(read,5000)
    return () => { current=false; window.clearInterval(timer) }
  },[experiment,version])
  const entries = history.filter(e=>e.experiment_id===experiment && (!version || e.plan_version===version))
  return <section className={styles.activity} aria-label="Evaluation history">
    <h2>Evaluation history</h2>{error ? <p role="status">{error}</p> : entries.length ? <ol>{entries.map((e,i)=><li key={String(e.evaluation_id ?? i)}>
      <strong>{({validation:"Validation",stress_test:"Chaos test",schedule:"Schedule"})[e.kind]}</strong>
      <span>{e.plan_version} · {new Date(e.recorded_at).toLocaleString()}</span>
      <details><summary>{typeof e.result.status==="string" ? e.result.status : "Recorded evaluation"}</summary><pre>{JSON.stringify(e.result,null,2)}</pre></details>
      {e.kind==="stress_test" && <TrialEvidence experiment={experiment} id={e.evaluation_id}/>}
    </li>)}</ol> : <p>No evaluations recorded for this selection.</p>}
  </section>
}
