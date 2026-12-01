"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ApiError } from "../../src/client/transport"
import { wire } from "../../src/client/wire"
import { bundledFixture, loadSchedule, type Snapshot } from "./data"
import { ScheduleChart } from "./schedule-chart"

type State = { data: Snapshot } | { error: string; details: string[] } | { loading: true }

function failure(error: unknown) {
  const message = error instanceof Error ? error.message : "The schedule request failed."
  if (error instanceof ApiError && error.body) {
    try {
      const { issues = [] } = wire("ErrorEnvelope")(error.body)
      return { error: message, details: issues.map(issue =>
        [issue.action_id, issue.rule_id, issue.remediation].filter(Boolean).join(" · ")) }
    } catch { /* The transport message also covers non-contract HTTP errors. */ }
  }
  return { error: message, details: [] }
}

function ScheduleRequest({ experiment, version, initial }: { experiment: string; version: string; initial?: Snapshot }) {
  const [state, setState] = useState<State>(initial ? { data: initial } : { loading: true })
  useEffect(() => {
    if (initial) return
    let current = true
    loadSchedule(experiment, version).then(data => {
      if (current) setState({ data })
    }).catch((error: unknown) => {
      if (current) setState(failure(error))
    })
    return () => { current = false }
  }, [experiment, version, initial])

  if ("loading" in state) return <p role="status">Loading {experiment || "fixture"} schedule…</p>
  if ("error" in state) return <>
    <div role="alert"><h2>Schedule unavailable</h2><p>{state.error}</p>
      {state.details.length > 0 && <ul>{state.details.map((detail, i) => <li key={i}>{detail}</li>)}</ul>}
    </div>
    {!experiment && (!version || version === bundledFixture.plan.plan_version) && <>
      <p>Showing the bundled fixture.</p><ScheduleChart data={bundledFixture} />
    </>}
  </>
  return <ScheduleChart data={state.data} />
}

export function ScheduleDesk({ experiment, version }: { experiment: string; version: string }) {
  const [refresh, setRefresh] = useState(0)
  const initial = !experiment && (!version || version === bundledFixture.plan.plan_version) && !refresh
    ? bundledFixture : undefined
  return <>
    <div className="schedule-controls">
      <details>
        <summary>Open an experiment</summary>
        <form action="/schedule" method="get" className="schedule-form">
          <label>Experiment ID <input name="experiment" defaultValue={experiment} required /></label>
          <label>Plan revision (optional) <input name="version" defaultValue={version} /></label>
          <button type="submit">Open schedule</button>
        </form>
      </details>
      <button type="button" className="schedule-refresh" onClick={() => setRefresh(count => count + 1)}>Refresh schedule</button>
      {experiment && <Link href="/schedule?fixture=1">View fixture</Link>}
    </div>
    <ScheduleRequest key={refresh} experiment={experiment} version={version} initial={initial} />
  </>
}
