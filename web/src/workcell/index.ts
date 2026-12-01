import type { ExecutionEvent, LabState, WorkflowPlan } from "../client/contracts.generated"
import type { StreamStatus } from "../client/events"
import { instrumentFields, readObservation, type Activity, type Evidence, type Operation, type PlacementReceipt } from "./evidence"
import { appendSample, type LocationSample, type PositionMarker } from "./motion"

export { describeWorkcellEvent, selectInstrumentOperation } from "./evidence"
export { samplePosition, type Point } from "./motion"

type Connection = LabState["connection"] | "pending" | "invalid"
type Field = { value: string | boolean | number | null; evidence: Evidence }
type Transfer = { plateId: string; from: Observation; to: Observation }
type Observation = Evidence & { location: string }
type Track = { updatedAtMs: number; lastObserved: Observation | null; samples: readonly LocationSample[] }

export type Workcell = {
  runId: string
  source: ExecutionEvent["source"]
  sequence: number
  connection: Connection
  snapshot: Evidence | null
  robotInvalidatedAtMs?: number
  resumedAtMs: number
  staleAfterMs: number
  robotLocationKey: string | null
  plates: ReadonlyMap<string, Track>
  robot: Track
  resources: ReadonlyMap<string, Field>
  activities: ReadonlyMap<string, Activity>
  operations: ReadonlyMap<string, { atMs: number; active: Operation | null }>
  placementReceipts: readonly PlacementReceipt[]
  transfers: readonly Transfer[]
}

const unknownTrack: Track = { updatedAtMs: -Infinity, lastObserved: null, samples: [] }

export function createWorkcell(
  runId: string,
  source: ExecutionEvent["source"],
  { robotLocationKey, staleAfterMs = 45_000, afterSequence = 0 }:
    { robotLocationKey?: string; staleAfterMs?: number; afterSequence?: number } = {},
): Workcell {
  if (!Number.isFinite(staleAfterMs) || staleAfterMs <= 0) throw new RangeError("Invalid observation age limit")
  if (!Number.isSafeInteger(afterSequence) || afterSequence < 0) throw new RangeError("Invalid initial cursor")
  return {
    runId, source, robotLocationKey: robotLocationKey ?? (source === "local_mock" ? "robot.location" : null),
    staleAfterMs, sequence: afterSequence, connection: "pending",
    snapshot: null, resumedAtMs: -Infinity, plates: new Map(), robot: unknownTrack, resources: new Map(), activities: new Map(), operations: new Map(), placementReceipts: [], transfers: [],
  }
}

function loseObservation(state: Workcell, connection: Connection): Workcell {
  const resources = new Map(state.resources)
  for (const [key, field] of resources) resources.set(key, { ...field, value: null })
  const plates = new Map(state.plates)
  for (const [id, track] of plates) plates.set(id, { ...track, samples: [] })
  return {
    ...state, connection, plates, robot: { ...state.robot, samples: [] },
    resources, activities: new Map(), operations: new Map(),
  }
}

export function applyWorkcellTransport(state: Workcell, status: StreamStatus): Workcell {
  switch (status) {
    case "reconnecting": return loseObservation(state, "disconnected")
    case "stale": case "invalid": return loseObservation(state, status)
    default: return state
  }
}

function isFresh(atMs: number, nowMs: number, staleAfterMs: number) {
  return nowMs >= atMs && nowMs - atMs < staleAfterMs
}

function updateTrack(previous: Track, location: unknown, evidence: Evidence, arrivalMs: number, staleAfterMs: number): Track {
  // An older placement receipt cannot overwrite a more recent inventory observation.
  if (evidence.atMs < previous.updatedAtMs) return previous
  if (typeof location !== "string" || !location.trim()) return { ...previous, updatedAtMs: evidence.atMs, samples: [] }
  const continuous = previous.lastObserved && isFresh(previous.lastObserved.atMs, arrivalMs, staleAfterMs)
    && isFresh(evidence.atMs, arrivalMs, staleAfterMs)
  return {
    updatedAtMs: evidence.atMs, lastObserved: { ...evidence, location },
    samples: appendSample(continuous ? previous.samples : [], { location, atMs: arrivalMs }),
  }
}

export function applyWorkcellEvent(state: Workcell, event: ExecutionEvent): Workcell {
  if (event.run_id !== state.runId || event.sequence <= state.sequence) return state
  if (event.sequence !== state.sequence + 1) return loseObservation(state, "invalid")
  const advanced: Workcell = { ...state, sequence: event.sequence }
  if (event.source !== state.source) return advanced
  if (event.plate_id && !advanced.plates.has(event.plate_id)) {
    advanced.plates = new Map(advanced.plates).set(event.plate_id, unknownTrack)
  }
  if (event.kind === "connection.stale") return loseObservation(advanced, "stale")
  if (event.kind === "connection.disconnected") return loseObservation(advanced, "disconnected")
  if (event.kind === "workcell.transfer.uncertain" && !event.payload.state) return loseObservation(advanced, "stale")

  let patch: ReturnType<typeof readObservation>
  try {
    patch = readObservation(event, state.activities)
  } catch {
    return loseObservation(advanced, "invalid")
  }
  if (!patch) return advanced
  const { evidence, connection, locations, replace, resources } = patch
  const lastTime = state.snapshot?.atMs ?? -Infinity
  if (patch.incremental && evidence.atMs < state.resumedAtMs) return advanced
  if (evidence.atMs < lastTime) {
    if (!patch.incremental) return loseObservation(advanced, "invalid")
    if (state.connection !== "connected") return advanced
  } else {
    advanced.snapshot = evidence
  }
  if (state.connection !== "pending" && state.connection !== "connected") advanced.resumedAtMs = evidence.atMs
  const arrivalMs = Math.max(lastTime, evidence.atMs)
  if (connection !== "connected") {
    const plates = new Map(advanced.plates)
    for (const id of Object.keys(locations)) if (!plates.has(id)) plates.set(id, unknownTrack)
    return loseObservation({ ...advanced, plates }, connection)
  }

  const plates = new Map(advanced.plates)
  const plateIds = replace ? new Set([...plates.keys(), ...Object.keys(locations)]) : Object.keys(locations)
  const moved: Transfer[] = []
  const placement = patch.placedAtMs === undefined ? evidence : { ...evidence, atMs: patch.placedAtMs }
  for (const id of plateIds) {
    const previous = plates.get(id) ?? unknownTrack
    const next = updateTrack(patch.inventory ? { ...previous, samples: [] } : previous, Object.hasOwn(locations, id) ? locations[id] : null,
      placement, arrivalMs, state.staleAfterMs)
    if (previous.lastObserved && next.lastObserved && previous.lastObserved.location !== next.lastObserved.location
        && next.samples.length > 1) moved.push({ plateId: id, from: previous.lastObserved, to: next.lastObserved })
    plates.set(id, next)
  }

  const fields = replace ? new Map<string, Field>() : new Map(state.resources)
  if (patch.started?.mover === "robot") {
    fields.delete("robot.gripper")
    fields.delete("robot.gripper_width_mm")
    fields.delete("robot.pose")
  }
  for (const { key, value } of instrumentFields(resources)) {
    if (evidence.atMs >= (fields.get(key)?.evidence.atMs ?? -Infinity)) fields.set(key, { value, evidence })
  }

  let robot = patch.started?.mover === "robot" ? { ...state.robot, samples: [] } : state.robot
  const configuredKey = state.robotLocationKey
  if (configuredKey && Object.hasOwn(resources, configuredKey)) {
    robot = updateTrack(robot, resources[configuredKey], evidence, arrivalMs, state.staleAfterMs)
  } else if (Object.hasOwn(resources, "robot.pose") || replace) {
    const pose = resources["robot.pose"]
    const location = typeof pose === "string" && pose.startsWith("SAFE_") ? pose.slice(5) : pose === "HOME" ? pose : null
    robot = updateTrack(robot, location, evidence, arrivalMs, state.staleAfterMs)
  }

  const explicitPose = configuredKey && Object.hasOwn(resources, configuredKey) || Object.hasOwn(resources, "robot.pose")
  if (explicitPose && !robot.samples.length && evidence.atMs >= state.robot.updatedAtMs)
    advanced.robotInvalidatedAtMs = evidence.atMs

  const activities = new Map(state.activities)
  if (event.kind === "workcell.reconciled") activities.clear()
  if (patch.started) activities.set(patch.started.startEventId, patch.started)
  if (patch.finished) activities.delete(patch.finished)
  if (patch.receipt) {
    const { plateId, actionId, mover, from, to } = patch.receipt
    for (const [id, intent] of activities) {
      if (intent.actionId === actionId && intent.plateId === plateId && intent.mover === mover &&
          (!intent.from || intent.from === from) && (!intent.to || intent.to === to) && intent.atMs <= evidence.atMs) activities.delete(id)
    }
  }
  if (patch.uncertainPlate) {
    for (const [id, activity] of activities) {
      if (activity.plateId === patch.uncertainPlate && activity.atMs <= evidence.atMs) activities.delete(id)
    }
  }

  const operations = new Map(state.operations)
  if (patch.operation) {
    const operation = patch.operation
    const key = JSON.stringify([operation.deviceId, operation.operation, operation.actionId])
    if (operation.atMs >= (operations.get(key)?.atMs ?? -Infinity)) {
      operations.set(key, {
        atMs: operation.atMs, active: event.kind === "instrument.operation.started" ? operation : null,
      })
    }
  }
  return {
    ...advanced, connection, plates, robot, resources: fields, activities, operations,
    placementReceipts: patch.receipt ? [...state.placementReceipts, patch.receipt] : state.placementReceipts,
    transfers: moved.length ? [...state.transfers, ...moved] : state.transfers,
  }
}

export type WorkcellMarker = PositionMarker & { lastObserved: Observation | null }

// Recordings have already passed readRecording's run, order and uniqueness checks.
// Initialize from the recording's first sequence so partial exports can be scrubbed too.
export function replayWorkcell(
  recording: readonly ExecutionEvent[], runId: string, source: ExecutionEvent["source"],
  throughSequence: number, nowMs: number, options?: { robotLocationKey?: string; staleAfterMs?: number },
) {
  const first = recording[0]
  let state = createWorkcell(runId, source, { ...options, afterSequence: first?.run_id === runId ? first.sequence - 1 : 0 })
  for (const event of recording) {
    if (event.sequence > throughSequence || Date.parse(event.timestamp) > nowMs) break
    state = applyWorkcellEvent(state, event)
  }
  return selectWorkcell(state, { nowMs, replay: true })
}

export function selectWorkcell(state: Workcell, { nowMs, replay = false }: { nowMs: number; replay?: boolean }) {
  const ageMs = state.snapshot ? nowMs - state.snapshot.atMs : NaN
  const connection = state.connection === "connected" &&
    !(ageMs >= 0 && ageMs < state.staleAfterMs) ? "stale" : state.connection

  function marker(track: Track, reservation?: Activity): WorkcellMarker {
    const lastObserved = track.lastObserved
    if (connection === "connected" && reservation && reservation.sequence >= (lastObserved?.sequence ?? 0)) {
      const status = isFresh(reservation.atMs, nowMs, state.staleAfterMs) ? "pending" : "stale"
      return { status, location: null, samples: [], lastObserved }
    }
    if (connection === "connected" && track.samples.length && lastObserved) {
      if (!isFresh(lastObserved.atMs, nowMs, state.staleAfterMs)) {
        return { status: "stale", location: null, samples: [], lastObserved }
      }
      return { status: "observed", location: lastObserved.location, samples: track.samples, lastObserved }
    }
    const status = connection === "pending" ? "pending" :
      (connection === "stale" || connection === "disconnected") ? "stale" : "unknown"
    return { status, location: null, samples: [], lastObserved }
  }

  function field(key: string) {
    const entry = state.resources.get(key)
    const observed = connection === "connected" && entry && isFresh(entry.evidence.atMs, nowMs, state.staleAfterMs)
    const status = observed && entry.value != null ? "observed" : connection === "pending" ? "pending"
      : connection === "stale" || connection === "disconnected" || (entry && !observed) ? "stale" : "unknown"
    return { key, status, value: status === "observed" ? entry?.value ?? null : null, evidence: entry?.evidence ?? null }
  }

  const operations = connection === "connected" ? Array.from(state.operations.values()).flatMap(
    ({ active }) => active && isFresh(active.atMs, nowMs, state.staleAfterMs) ? [active] : []) : []
  const operationsByDevice = new Map<string, Operation[]>()
  for (const operation of operations) {
    const group = operationsByDevice.get(operation.deviceId)
    if (group) group.push(operation)
    else operationsByDevice.set(operation.deviceId, [operation])
  }
  const reservations = Array.from(state.activities.values())
  const activities = connection === "connected"
    ? reservations.filter(activity => isFresh(activity.atMs, nowMs, state.staleAfterMs)) : []
  const inFlight = new Map(reservations.map(activity => [activity.plateId, activity]))
  return {
    activities, operations, operationsByDevice, placementReceipts: state.placementReceipts, transfers: state.transfers,
    resources: Array.from(state.resources.keys(), field), gripper: field("robot.gripper"),
    runId: state.runId, source: state.source, replay, sequence: state.sequence, connection, snapshot: state.snapshot,
    robotInvalidatedAtMs: state.robotInvalidatedAtMs, robot: marker(state.robot, reservations.find(activity => activity.mover === "robot")),
    plates: Array.from(state.plates, ([id, track]) => ({ id, ...marker(track, inFlight.get(id)) })),
  }
}

// Plan predictions retain their action and revision. They never enter the observed reducer.
export function selectPredictedEffects(plan: WorkflowPlan) {
  return plan.actions.flatMap(action => Object.entries(action.expected_effects ?? {}).map(([field, value]) => ({
    status: "predicted" as const, planVersion: plan.plan_version, actionId: action.action_id, field, value,
  })))
}
