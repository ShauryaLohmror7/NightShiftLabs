import type { ExecutionEvent, LabState, WorkflowPlan } from "../client/contracts.generated"
import type { StreamStatus } from "../client/events"
import { wire } from "../client/wire"
import { appendSample, type LocationSample, type PositionMarker } from "./motion"

export { samplePosition, type Point } from "./motion"

type Connection = LabState["connection"] | "pending" | "invalid"
type Evidence = { eventId: string; evidenceIds: readonly string[]; atMs: number; sequence: number }
type Observation = Evidence & { location: string }
type Track = { lastObserved: Observation | null; samples: readonly LocationSample[] }

export type Workcell = {
  runId: string
  source: ExecutionEvent["source"]
  sequence: number
  connection: Connection
  snapshot: Evidence | null
  staleAfterMs: number
  robotLocationKey: string | null
  plates: ReadonlyMap<string, Track>
  robot: Track
}

const unknownTrack: Track = { lastObserved: null, samples: [] }
const readSnapshot = wire("LabState")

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
    snapshot: null, plates: new Map(), robot: unknownTrack,
  }
}

export function applyWorkcellTransport(state: Workcell, status: StreamStatus): Workcell {
  // A heartbeat or a reopened socket carries no fresh position evidence.
  switch (status) {
    case "reconnecting": return { ...state, connection: "disconnected" }
    case "stale": return { ...state, connection: "stale" }
    case "invalid": return { ...state, connection: "invalid" }
    default: return state
  }
}

function updateTrack(previous: Track, location: unknown, evidence: Evidence, continuous: boolean): Track {
  if (typeof location !== "string" || !location.trim()) return { ...previous, samples: [] }
  return {
    lastObserved: { ...evidence, location },
    samples: appendSample(continuous ? previous.samples : [], { location, atMs: evidence.atMs }),
  }
}

export function applyWorkcellEvent(state: Workcell, event: ExecutionEvent): Workcell {
  if (event.run_id !== state.runId || event.sequence <= state.sequence) return state
  if (event.sequence !== state.sequence + 1) return { ...state, connection: "invalid" }
  const advanced: Workcell = { ...state, sequence: event.sequence }
  if (event.source !== state.source) return advanced
  if (event.plate_id && !advanced.plates.has(event.plate_id)) {
    advanced.plates = new Map(advanced.plates).set(event.plate_id, unknownTrack)
  }
  if (event.kind === "connection.stale") return { ...advanced, connection: "stale" }
  if (event.kind !== "lab_state.observed") return advanced

  let snapshot: LabState
  try {
    snapshot = readSnapshot(event.payload)
  } catch {
    return { ...advanced, connection: "invalid" }
  }
  const atMs = Date.parse(snapshot.timestamp)
  if (snapshot.source !== event.source || !Number.isFinite(atMs) || atMs !== Date.parse(event.timestamp)
      || !snapshot.evidence_ids.length || (state.snapshot && atMs < state.snapshot.atMs)) {
    return { ...advanced, connection: "invalid" }
  }
  const evidence = { eventId: event.event_id, sequence: event.sequence, evidenceIds: snapshot.evidence_ids, atMs }
  if (snapshot.connection !== "connected") {
    const plates = new Map(advanced.plates)
    for (const id of Object.keys(snapshot.plate_locations)) {
      if (!plates.has(id)) plates.set(id, unknownTrack)
    }
    return { ...advanced, plates, snapshot: evidence, connection: snapshot.connection }
  }
  const continuous = state.connection === "connected" && state.snapshot !== null
    && atMs - state.snapshot.atMs < state.staleAfterMs
  const locations = new Map(Object.entries(snapshot.plate_locations))
  const plateIds = new Set([...advanced.plates.keys(), ...locations.keys()])
  const plates = new Map<string, Track>()
  for (const id of plateIds) {
    plates.set(id, updateTrack(state.plates.get(id) ?? unknownTrack, locations.get(id), evidence, continuous))
  }
  const robotLocation = state.robotLocationKey ? snapshot.resource_states[state.robotLocationKey] : null
  const robot = updateTrack(state.robot, robotLocation, evidence, continuous)
  return { ...advanced, snapshot: evidence, connection: "connected", plates, robot }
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
  return { ...selectWorkcell(state, { nowMs }), replay: true }
}

export function selectWorkcell(state: Workcell, { nowMs }: { nowMs: number }) {
  const ageMs = state.snapshot ? nowMs - state.snapshot.atMs : NaN
  const connection = state.connection === "connected" &&
    !(ageMs >= 0 && ageMs < state.staleAfterMs) ? "stale" : state.connection

  function marker(track: Track): WorkcellMarker {
    const lastObserved = track.lastObserved
    if (connection === "connected" && track.samples.length && lastObserved) {
      return { status: "observed", location: lastObserved.location, samples: track.samples, lastObserved }
    }
    const status = connection === "pending" ? "pending" :
      (connection === "stale" || connection === "disconnected") ? "stale" : "unknown"
    return { status, location: null, samples: [], lastObserved }
  }

  return {
    runId: state.runId, source: state.source, replay: false, sequence: state.sequence, connection, snapshot: state.snapshot,
    robot: marker(state.robot),
    plates: Array.from(state.plates, ([id, track]) => ({ id, ...marker(track) })),
  }
}

// Plan predictions retain their action and revision. They never enter the observed reducer.
export function selectPredictedEffects(plan: WorkflowPlan) {
  return plan.actions.flatMap(action => Object.entries(action.expected_effects ?? {}).map(([field, value]) => ({
    status: "predicted" as const, planVersion: plan.plan_version, actionId: action.action_id, field, value,
  })))
}
