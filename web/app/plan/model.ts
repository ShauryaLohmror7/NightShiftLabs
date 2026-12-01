import type { Action, Condition, WorkflowPlan } from "../../src/client/contracts.generated"

export function conditionText(condition: Condition) {
  return `${condition.action_id}.${condition.field} = ${JSON.stringify(condition.equals)}`
}

export function connections(action: Action) {
  const links = new Map<string, string[]>()
  function add(source: string, label: string) {
    links.set(source, [...(links.get(source) ?? []), label])
  }
  for (const id of action.depends_on ?? []) add(id, "After")
  if (action.when) add(action.when.action_id, "If " + conditionText(action.when))
  if (action.window) {
    const w = action.window
    add(w.anchor_action_id, `${w.earliest_s}–${w.latest_s} s from ${w.anchor_edge}`)
  }
  if (action.repeat_until) {
    const exit = conditionText(action.repeat_until)
    if (action.repeat_until.action_id !== action.action_id) {
      add(action.repeat_until.action_id, "Repeat condition input")
    }
    add(action.action_id, `Until ${exit} · max ${action.max_iterations ?? 1}`)
  }
  return Array.from(links, ([source, labels]) => ({
    source, target: action.action_id, label: labels.join(" · "),
    loop: source === action.action_id && !!action.repeat_until,
    conditional: source === action.when?.action_id,
  }))
}

// Rank by prerequisites, including conditions and time anchors. A bounded repeat
// belongs to its own node and does not add a prerequisite to the DAG.
export function graphModel(plan: WorkflowPlan) {
  const edges = plan.actions.flatMap(connections)
  const ranks = new Map(plan.actions.map(a => [a.action_id, 0]))
  const counts = new Map(ranks)
  const children = new Map<string, string[]>()
  for (const edge of edges) {
    if (edge.loop) continue
    if (!ranks.has(edge.source)) throw new Error("Missing action " + edge.source)
    counts.set(edge.target, counts.get(edge.target)! + 1)
    const next = children.get(edge.source) ?? []
    next.push(edge.target)
    children.set(edge.source, next)
  }
  const queue = [...counts].filter(([, count]) => !count).map(([id]) => id)
  for (const id of queue) {
    for (const next of children.get(id) ?? []) {
      ranks.set(next, Math.max(ranks.get(next)!, ranks.get(id)! + 1))
      counts.set(next, counts.get(next)! - 1)
      if (!counts.get(next)) queue.push(next)
    }
  }
  if (queue.length !== plan.actions.length) throw new Error("Plan dependencies contain a cycle or duplicate ID.")
  const lanes = new Map<number, number>()
  const nodes = plan.actions.map(action => {
    const rank = ranks.get(action.action_id)!
    const lane = lanes.get(rank) ?? 0
    lanes.set(rank, lane + 1)
    return { action, position: { x: lane * 440, y: rank * 190 } }
  })
  return { nodes, edges }
}

function sortedValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortedValue)
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)
      .map(([key, item]) => [key, sortedValue(item)]))
  }
  return value
}

export function displayValue(value: unknown) {
  if (value === undefined) return "Absent"
  return JSON.stringify(sortedValue(value))
}

const defaults = {
  depends_on: [], resources: [], parameters: {}, expected_effects: {},
  when: null, window: null, repeat_until: null, max_iterations: 1, form: null,
}

export function diffActions(parent: WorkflowPlan, plan: WorkflowPlan) {
  const before = new Map(parent.actions.map(a => [a.action_id, a]))
  const after = new Map(plan.actions.map(a => [a.action_id, a]))
  const changes = []
  for (const id of new Set([...after.keys(), ...before.keys()])) {
    const old = before.get(id)
    const current = after.get(id)
    if (!old || !current) {
      changes.push({ id, kind: current ? "Added" : "Removed", operation: (current ?? old)!.operation, fields: [] })
      continue
    }
    const a = { ...defaults, ...old }
    const b = { ...defaults, ...current }
    const fields = (Object.keys(a) as (keyof Action)[]).filter(key => displayValue(a[key]) !== displayValue(b[key]))
      .map(key => ({ key, before: displayValue(a[key]), after: displayValue(b[key]) }))
    if (fields.length) changes.push({ id, kind: "Changed", operation: current.operation, fields })
  }
  return changes
}

export function planUrl(experiment: string | null, version?: string, action?: string, run?: string | null) {
  const query = new URLSearchParams()
  if (experiment !== null) query.set("experiment", experiment)
  if (version !== undefined) query.set("version", version)
  if (action !== undefined) query.set("action", action)
  if (run) query.set("run", run)
  return "/plan" + (query.size ? "?" + query : "")
}
