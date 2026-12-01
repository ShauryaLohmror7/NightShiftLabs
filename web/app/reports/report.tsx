"use client"

import { useEffect, useState } from "react"
import { loadReport, reportError } from "./report-source"
import type { ExperimentResult } from "../../src/client/contracts.generated"
import { Measurements } from "./measurements-view"
import { Trace } from "./trace"

const provenance = { local_mock: "Local mock", platform: "Platform simulation", replay: "Replay" }
const titleCase = (label: string) => label.charAt(0).toUpperCase() + label.slice(1)

function download(report: ExperimentResult) {
  const blob = new Blob([JSON.stringify(report, null, 2) + "\n"], { type: "application/json" })
  const href = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = href
  link.download = "report-" + report.run_id.replace(/[^\w.-]/g, "_") + ".json"
  link.click()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export function ReportView({ report, fixture }: { report: ExperimentResult; fixture: boolean }) {
  const context = new URLSearchParams({ experiment: report.experiment_id, version: report.plan_version, run: report.run_id })
  return <>
    <dl className="report-summary">
      <div><dt>Data source</dt><dd>{fixture ? "Contract fixture · " : ""}{provenance[report.source]}</dd></div>
      <div><dt>Execution</dt><dd>{titleCase(report.run_status)}</dd></div>
      <div><dt>Scientific verification</dt><dd data-verdict={report.verification}>{titleCase(report.verification)}</dd></div>
    </dl>
    <p className="report-meta">Run <code>{report.run_id}</code> · Experiment <code>{report.experiment_id}</code> · Plan <code>{report.plan_version}</code></p>
    {!fixture && <nav aria-label="Report sources" className="report-links">
      <a href={"/studio?" + context}>Open protocol</a><a href={"/plan?" + context}>View recorded plan</a>
    </nav>}
    <Measurements result={report.result}/>
    <Trace report={report} fixture={fixture}/>
    <section><h2>Result record</h2>
      <details><summary>Inspect result JSON</summary><pre>{JSON.stringify(report.result, null, 2)}</pre></details>
      <button type="button" onClick={() => download(report)}>Download report JSON</button>
    </section>
  </>
}

export function Report({ run }: { run?: string }) {
  const [report, setReport] = useState<ExperimentResult>()
  const [error, setError] = useState<{ heading: string; detail: string }>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    void loadReport(run).then(data => {
      if (active) setReport(data)
    }).catch((reason: unknown) => {
      if (!active) return
      setError(reportError(reason, run))
    })
    return () => { active = false }
  }, [run, attempt])
  if (error) return <div role="alert"><h2>{error.heading}</h2><p>{error.detail}</p>
    <button onClick={() => { setError(undefined); setAttempt(n => n + 1) }}>Retry</button></div>
  if (!report) return <p role="status">{run ? "Loading run report…" : "Loading local contract fixture…"}</p>
  return <ReportView report={report} fixture={!run}/>
}
