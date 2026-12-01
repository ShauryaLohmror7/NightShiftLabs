"use client"

import { useState } from "react"
import type { Snapshot } from "./data"
import { seconds, type Row } from "./timeline"

function position(start: number, end: number, extent: number) {
  return { left: extent ? `${100 * (start / extent)}%` : 0, width: extent ? `${100 * ((end - start) / extent)}%` : 0 }
}

function TimelineGroup({ name, rows, extent }: { name: string; rows: Row[]; extent: number }) {
  return <tbody>
    <tr><th colSpan={3} scope="rowgroup" className="schedule-group">{name}</th></tr>
    {!rows.length && <tr><td colSpan={3}>No intervals in this view.</td></tr>}
    {rows.map(({ interval, window, windowLabel, issues }, index) => <tr key={index}>
      <th scope="row"><code>{interval.action_id}</code><small>{interval.resources.join(" · ") || "No resource claimed"}</small></th>
      <td><div className="schedule-track" aria-hidden="true">
        {window && <i className="schedule-band" style={position(window.start, window.end, extent)} />}
        <i className={`schedule-bar ${name === "Baseline" ? "schedule-baseline" : ""} ${issues.length ? "schedule-flagged" : ""}`}
          style={position(interval.start_s, interval.end_s, extent)} />
      </div></td>
      <td><code>{seconds(interval.start_s)} – {seconds(interval.end_s)}</code>
        <small>Duration {seconds(interval.end_s - interval.start_s)}</small>
        {windowLabel && <small>Allowed start {window && <strong>{seconds(window.start)}–{seconds(window.end)} · </strong>}{windowLabel}</small>}
        {issues.map((issue, i) => <small className="schedule-issue" key={i}>{issue}</small>)}
      </td>
    </tr>)}
  </tbody>
}

export function ScheduleChart({ data }: { data: Snapshot }) {
  const { chart, mode, fixture, plan, schedule } = data
  const [resource, setResource] = useState("")
  const series = [chart.baseline, chart.candidate]
  const resources = [...new Set(series.flatMap(group => group.rows.flatMap(row => row.interval.resources)))].sort()
  const flagged = series.reduce((count, group) => count + group.rows.filter(row => row.issues.length).length, 0)
  const selected = (rows: Row[]) => rows.filter(row => !resource || row.interval.resources.includes(resource))
  const basis = schedule.basis === "estimated" ? "Estimated" : "Observed"
  const { difference, extent } = chart
  const comparison = difference === null ? "Unavailable" : difference === 0 ? "Same finish time" :
    `${seconds(Math.abs(difference))} ${difference < 0 ? "earlier" : "later"}`
  return <>
    <p className="schedule-source">{mode === "platform" ? "PLATFORM SIMULATION" : "LOCAL MOCK"}{fixture && " · FIXTURE"}
      <span>{plan.experiment_id} / {plan.plan_version}</span></p>
    <h2>{basis} timeline</h2>
    <p>{schedule.basis === "estimated" ? "Both schedules use forecast times." : "Both schedules use observed interval times."} All offsets are seconds from the same run origin.</p>
    <dl className="schedule-summary">
      <div><dt>Baseline finish</dt><dd>{chart.baseline.finish === null ? "Unavailable" : seconds(chart.baseline.finish)}</dd></div>
      <div><dt>Candidate finish</dt><dd>{chart.candidate.finish === null ? "Unavailable" : seconds(chart.candidate.finish)}</dd></div>
      <div><dt>{basis} change from baseline</dt><dd>{comparison}</dd></div>
    </dl>
    {difference === null && <p>Comparison requires both timelines to cover the same actions with resolved timing and resource checks.</p>}
    {flagged > 0 && <p className="schedule-issue" role="status">{flagged} {flagged === 1 ? "interval needs" : "intervals need"} review across the full schedule.</p>}
    <div className="schedule-filter"><h2>Resource intervals</h2>
      <label>Resource <select value={resource} onChange={event => setResource(event.target.value)}>
        <option value="">All resources</option>{resources.map(id => <option key={id}>{id}</option>)}
      </select></label></div>
    <div className="schedule-scroller" role="region" aria-label="Schedule intervals" tabIndex={0}>
      <table className="schedule-gantt">
        <caption>{basis} intervals by action. Outlined bands show allowed start windows.</caption>
        <thead><tr><th scope="col">Action / resource</th>
          <th scope="col">Elapsed time <span className="schedule-axis"><span>0 s</span><span>{seconds(extent)}</span></span></th>
          <th scope="col">Start – finish</th></tr></thead>
        <TimelineGroup name="Baseline" rows={selected(chart.baseline.rows)} extent={extent} />
        <TimelineGroup name="Optimization candidate" rows={selected(chart.candidate.rows)} extent={extent} />
      </table>
    </div>
  </>
}
