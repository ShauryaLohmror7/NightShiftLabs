"use client"

import Link from "next/link"
import {useEffect, useState} from "react"
import {api} from "../../src/client/api"
import {RecordedReport} from "../reports/capture"
import "../reports/report.css"
import styles from "../workspace-nav.module.css"

export function ControllerRecording({run,report}: {run:string;report:boolean}) {
  const [record,setRecord] = useState<Awaited<ReturnType<typeof api.platformRecording>>>()
  const [error,setError] = useState("")
  useEffect(()=>{
    let current=true
    let timer:ReturnType<typeof setTimeout>
    async function read() {
      try {
        const next=await api.platformRecording(run)
        if (!current) return
        setRecord(next)
        setError("")
        if (next.level !== null) return
      } catch(e) { if (current) setError(e instanceof Error ? e.message : "Controller lookup failed.") }
      if (current) timer=setTimeout(read,10000)
    }
    void read()
    return ()=>{current=false;clearTimeout(timer)}
  },[run])
  const id=record?.platform_run_id
  if (id && record?.level && report) return <article className="workspace science-report">
    <h1>Scientific report</h1><p>Controller job <code>{run}</code></p>
    <RecordedReport id={id} level={String(record.level)}/></article>
  return <section className={styles.controller} aria-label="Platform evidence">
    <div><h2>{report ? "Scientific report" : "Platform evidence"}</h2>
      <p>Controller job <code>{run}</code></p>
      {id && <p>UniteLabs run <code>{id}</code></p>}
      {error ? <p role="alert">{error}</p> : !record ? <p>Checking the controller receipt…</p> :
        !id ? <p>Waiting for the controller to record the UniteLabs run ID.</p> :
        record.level===null && <p>Waiting for the published evidence for this run.</p>}</div>
    {id && record?.level && <Link href={"/lab?"+new URLSearchParams({level:String(record.level),capture:id})}>Replay workcell evidence</Link>}
  </section>
}
