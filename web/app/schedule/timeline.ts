import type { Interval, Schedule, WorkflowPlan } from "../../src/client/contracts.generated"

type StartWindow = { start: number; end: number }
export type Row = {
  interval: Interval
  window?: StartWindow
  windowLabel?: string
  issues: string[]
}

export function seconds(value: number) {
  return `${Number(value.toPrecision(14))} s`
}

function analyze(intervals: Interval[], plan: WorkflowPlan) {
  const actions = new Map(plan.actions.map(action => [action.action_id, action]))
  const occurrences = new Map<string, Interval[]>()
  const byResource = new Map<string, Row[]>()
  const rows: Row[] = []
  let finish: number | null = null
  let extent = 0

  for (const interval of [...intervals].sort((a, b) => a.start_s - b.start_s)) {
    const { start_s, end_s, action_id } = interval
    if (![start_s, end_s].every(Number.isFinite) || start_s < 0 || end_s < start_s) {
      throw new Error(`Invalid interval for ${action_id}.`)
    }
    const row: Row = { interval, issues: [] }
    rows.push(row)
    if (!occurrences.has(action_id)) occurrences.set(action_id, [])
    occurrences.get(action_id)!.push(interval)
    finish = Math.max(finish ?? 0, end_s)

    if (!actions.has(action_id)) row.issues.push("Action missing from this plan revision.")
    if (end_s === start_s) continue
    for (const resource of new Set(interval.resources)) {
      const active = (byResource.get(resource) ?? []).filter(other => other.interval.end_s > start_s)
      for (const other of active) {
        const overlap = `${resource} overlaps at ${seconds(start_s)}–${seconds(Math.min(other.interval.end_s, end_s))}`
        row.issues.push(`${overlap} with ${other.interval.action_id}.`)
        other.issues.push(`${overlap} with ${action_id}.`)
      }
      active.push(row)
      byResource.set(resource, active)
    }
  }

  for (const row of rows) {
    const window = actions.get(row.interval.action_id)?.window
    if (!window) continue
    row.windowLabel = `${seconds(window.earliest_s)}–${seconds(window.latest_s)} after ${window.anchor_action_id} ${window.anchor_edge}`
    const anchors = occurrences.get(window.anchor_action_id)
    if (anchors?.length !== 1) {
      row.issues.push("Start window unresolved. A unique anchor interval is required.")
      continue
    }
    const anchor = window.anchor_edge === "start" ? anchors[0].start_s : anchors[0].end_s
    const start = anchor + window.earliest_s
    const end = anchor + window.latest_s
    if (!Number.isFinite(end) || start > end) throw new Error("Invalid start window.")
    row.window = { start, end }
    extent = Math.max(extent, end)
    // Addition of decimal offsets can differ by one floating-point unit at the boundary.
    if (row.interval.start_s < start - Number.EPSILON * start || row.interval.start_s > end + Number.EPSILON * end) {
      row.issues.push("Start falls outside the allowed window.")
    }
  }
  return { rows, finish, extent: Math.max(finish ?? 0, extent), occurrences }
}

export function timeline(schedule: Schedule, plan: WorkflowPlan) {
  if (schedule.plan_version !== plan.plan_version) throw new Error("Schedule and plan versions differ.")
  const baseline = analyze(schedule.baseline, plan)
  const candidate = analyze(schedule.intervals, plan)
  const sameActions = baseline.occurrences.size === candidate.occurrences.size &&
    [...baseline.occurrences].every(([id, entries]) => candidate.occurrences.get(id)?.length === entries.length)
  const complete = plan.actions.every(action => action.when || candidate.occurrences.has(action.action_id))
  const issues = [baseline, candidate].some(series => series.rows.some(row => row.issues.length))
  const comparable = sameActions && complete && !issues
  const difference = comparable && baseline.finish !== null && candidate.finish !== null
    ? candidate.finish - baseline.finish : null
  return { baseline, candidate, difference, extent: Math.max(baseline.extent, candidate.extent) }
}
