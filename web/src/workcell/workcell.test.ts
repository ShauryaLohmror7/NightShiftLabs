import assert from "node:assert/strict"
import test from "node:test"
import stateFixture from "../../../contracts/v1/fixtures/LabState.json"
import eventFixture from "../../../contracts/v1/fixtures/ExecutionEvent.json"
import planFixture from "../../../contracts/v1/fixtures/WorkflowPlan.json"
import type { ExecutionEvent, LabState } from "../client/contracts.generated"
import { wire } from "../client/wire"
import {
  applyWorkcellEvent, applyWorkcellTransport, createWorkcell, replayWorkcell, samplePosition, selectPredictedEffects,
  selectWorkcell, type Point, type Workcell,
} from "./index"
import { MOTION_MS } from "./motion"

const base = Date.parse("2026-12-01T10:00:00Z")
const start = () => createWorkcell("fixture-run", "local_mock", { staleAfterMs: 2000 })
const view = (state: Workcell, offset: number) => selectWorkcell(state, { nowMs: base + offset })
const resolve = (name: string): Point | null => {
  const anchors: Record<string, Point> = { IN_1: [0, 0, 0], READER: [4, 8, 12], OUT_1: [8, 0, 0] }
  return anchors[name] ?? null
}

function observed(sequence: number, offset: number, plate: string | null, robot: string | null = null): ExecutionEvent {
  const timestamp = new Date(base + offset).toISOString()
  const payload: LabState = {
    timestamp, source: "local_mock", connection: "connected", plate_locations: { tray: plate },
    resource_states: { "robot.location": robot }, evidence_ids: [`sensor-${sequence}`],
  }
  return {
    run_id: "fixture-run", event_id: `event-${sequence}`, sequence, timestamp, source: "local_mock",
    plan_version: "v1", kind: "lab_state.observed", payload,
  }
}

test("canonical stale event and LabState identify missing evidence without supplying geometry", () => {
  const loss = wire("ExecutionEvent")(eventFixture)
  let state = applyWorkcellEvent(start(), loss)
  assert.equal(view(state, 0).connection, "stale")
  const snapshot = { ...observed(2, 0, null), payload: stateFixture }
  state = applyWorkcellEvent(state, snapshot)
  const frame = view(state, 0)
  assert.deepEqual(frame.snapshot?.evidenceIds, [loss.event_id])
  assert.equal(frame.plates[0].id, "fixture-plate")
  assert.equal(frame.plates[0].location, null)
  assert.equal(frame.robot.location, null)
})

test("plan effects, commands, operator prompts and completed runs never confirm movement", () => {
  const predictions = selectPredictedEffects(wire("WorkflowPlan")(planFixture))
  assert.deepEqual(predictions, [{
    status: "predicted", planVersion: "v1", actionId: "close-carrier", field: "carrier", value: "retracted",
  }])
  let state = start()
  for (const kind of ["action.requested", "action.completed", "operator.prompt_logged", "result.logged", "run.status"]) {
    const event = { ...observed(state.sequence + 1, 0, "READER"), kind, plate_id: "tray" }
    state = applyWorkcellEvent(state, event)
  }
  const pending = view(state, 0)
  assert.equal(pending.robot.status, "pending")
  assert.equal(pending.plates[0].status, "pending")
  assert.equal(samplePosition(pending.plates[0], resolve, base), null)
  state = applyWorkcellEvent(state, observed(6, 10, "IN_1"))
  state = applyWorkcellEvent(state, { ...observed(7, 20, "READER"), kind: "action.completed" })
  const frame = view(state, 20)
  assert.equal(frame.plates[0].location, "IN_1")
  assert.equal(frame.robot.status, "unknown")
  assert.equal(frame.plates[0].lastObserved?.eventId, "event-6")
})

test("replay prefixes reproduce incremental state, plate identities, original source and timing", () => {
  const first = observed(1, 0, "IN_1", "OUT_1")
  first.payload.plate_locations = { tray: "IN_1", second: "HETTICH_POSITION_2" }
  const second = observed(2, 600, "READER", "IN_1")
  second.payload.plate_locations = { tray: "READER", second: "HETTICH_POSITION_2" }
  const log = [first, second]
  let live = start()
  for (const event of log) live = applyWorkcellEvent(live, event)
  for (const offset of [900, 0, 750, 599, 600, 900]) {
    const frame = replayWorkcell(log, "fixture-run", "local_mock", 2, base + offset)
    assert.equal(frame.source, "local_mock")
    assert.equal(frame.plates[1].location, "HETTICH_POSITION_2")
    assert.equal(samplePosition(frame.plates[1], resolve, base + offset), null)
    assert.equal(frame.replay, true)
    if (offset >= 600) assert.deepEqual(frame, { ...view(live, offset), replay: true })
    else assert.equal(frame.plates[0].location, "IN_1")
  }
  const frame = view(live, 750)
  assert.equal(frame.robot.location, "IN_1")
  assert.deepEqual(frame.robot.lastObserved?.evidenceIds, ["sensor-2"])
  assert.deepEqual(samplePosition(frame.robot, resolve, base + 750), [4, 0, 0])
})

test("scrubbing a partial recording respects the cursor, clock and observed robot resource key", () => {
  const first = observed(30, 0, "STX_C1_L2")
  first.payload.resource_states = { "fixture-arm.station": "IN_2" }
  const second = observed(31, 100, "STX_TRANSFER")
  const replay = (cursor: number, offset: number) => replayWorkcell(
    [first, second], "fixture-run", "local_mock", cursor, base + offset,
    { robotLocationKey: "fixture-arm.station", staleAfterMs: 2000 },
  )
  assert.equal(replay(29, 100).robot.status, "pending")
  assert.equal(replay(31, -1).plates.length, 0)
  assert.equal(replay(30, 100).robot.location, "IN_2")
  assert.equal(replay(31, 100).robot.status, "unknown")
  assert.equal(replay(31, 99).plates[0].location, "STX_C1_L2")
  assert.equal(replay(30, 2000).plates[0].status, "stale")
})

test("display eases only after the new endpoint is observed, honors reduced motion and clamps at rest", () => {
  const state = [observed(1, 0, "IN_1"), observed(2, 100, "READER")].reduce(applyWorkcellEvent, start())
  const marker = view(state, 100).plates[0]
  assert.equal(marker.location, "READER")
  assert.deepEqual(samplePosition(marker, resolve, base + 100), [0, 0, 0])
  assert.deepEqual(samplePosition(marker, resolve, base + 100 + MOTION_MS / 2), [2, 4, 6])
  assert.deepEqual(samplePosition(marker, resolve, base + 100, { reducedMotion: true }), [4, 8, 12])
  assert.deepEqual(samplePosition(marker, resolve, base + 1500), [4, 8, 12])
  const same = applyWorkcellEvent(state, observed(3, 250, "READER"))
  assert.deepEqual(samplePosition(view(same, 250).plates[0], resolve, base + 250), [2, 4, 6])
  const retarget = applyWorkcellEvent(state, observed(3, 250, "OUT_1"))
  assert.deepEqual(samplePosition(view(retarget, 250).plates[0], resolve, base + 250), [2, 4, 6])
})

test("age, explicit loss and transport failure suppress current markers until fresh evidence", () => {
  const state = applyWorkcellEvent(start(), observed(1, 0, "IN_1", "READER"))
  assert.equal(view(state, -1).connection, "stale")
  assert.equal(view(state, 1999).connection, "connected")
  assert.equal(view(state, 2000).connection, "stale")
  for (const loss of ["reconnecting", "stale", "invalid"] as const) {
    const unavailable = applyWorkcellTransport(state, loss)
    const reopened = applyWorkcellTransport(unavailable, "connected")
    const frame = view(reopened, 10)
    assert.equal(frame.robot.location, null)
    assert.equal(frame.plates[0].location, null)
    assert.equal(frame.robot.lastObserved?.location, "READER")
    const recovered = applyWorkcellEvent(reopened, observed(2, 100, "OUT_1", "IN_1"))
    assert.deepEqual(samplePosition(view(recovered, 100).robot, resolve, base + 100), [0, 0, 0])
  }
  const expired = applyWorkcellEvent(state, observed(2, 2000, "OUT_1"))
  assert.deepEqual(samplePosition(view(expired, 2000).plates[0], resolve, base + 2000), [8, 0, 0])
  const lost = observed(2, 200, "OUT_1")
  lost.payload.connection = "disconnected"
  const frame = view(applyWorkcellEvent(state, lost), 200)
  assert.equal(frame.connection, "disconnected")
  assert.equal(frame.plates[0].lastObserved?.location, "IN_1")
})

test("full replacement treats omitted and null positions as unknown and breaks animation continuity", () => {
  const state = applyWorkcellEvent(start(), observed(1, 0, "IN_1", "READER"))
  for (const locations of [{ tray: null }, {}]) {
    const lost = observed(2, 50, null)
    lost.payload.plate_locations = locations
    lost.payload.resource_states = { "some.other.robot.target": "OUT_1" }
    const partial = applyWorkcellEvent(state, lost)
    const frame = view(partial, 50)
    assert.equal(frame.plates[0].status, "unknown")
    assert.equal(frame.robot.status, "unknown")
    assert.deepEqual(frame.plates[0].lastObserved?.evidenceIds, ["sensor-1"])
    const recovered = applyWorkcellEvent(partial, observed(3, 70, "READER", "IN_1"))
    assert.deepEqual(samplePosition(view(recovered, 70).plates[0], resolve, base + 70), [4, 8, 12])
  }
})

test("wrong runs, mixed sources, repeated sequences and gaps cannot introduce live movement", () => {
  let live = createWorkcell("fixture-run", "platform")
  const local = observed(1, 0, "IN_1")
  assert.equal(applyWorkcellEvent(live, { ...local, run_id: "unrelated" }), live)
  live = applyWorkcellEvent(live, local)
  assert.equal(view(live, 0).plates.length, 0)
  const arrived = observed(2, 100, "READER", "OUT_1")
  arrived.source = "platform"
  arrived.payload.source = "platform"
  const current = applyWorkcellEvent(live, arrived)
  assert.equal(view(current, 100).plates[0].location, "READER")
  assert.equal(view(current, 100).robot.location, null)
  assert.equal(applyWorkcellEvent(current, local), current)
  const gap = applyWorkcellEvent(current, { ...arrived, sequence: 4 })
  assert.equal(gap.sequence, 2)
  assert.equal(view(gap, 100).connection, "invalid")
  assert.equal(view(gap, 100).plates[0].location, null)
})

test("invalid observations fail closed, including source, timestamp, schema and evidence mismatch", () => {
  const state = applyWorkcellEvent(start(), observed(1, 0, "IN_1"))
  const next = observed(2, 10, "READER")
  for (const change of [{ source: "platform" }, { timestamp: "bad" }, { plate_locations: { tray: 3 } },
    { evidence_ids: [] }, { timestamp: new Date(base).toISOString() }]) {
    const invalid = applyWorkcellEvent(state, { ...next, payload: { ...next.payload, ...change } })
    assert.equal(view(invalid, 10).connection, "invalid")
    assert.equal(view(invalid, 10).plates[0].location, null)
  }
  const delayed = applyWorkcellEvent(state, observed(2, -10, "READER"))
  assert.equal(view(delayed, 0).connection, "invalid")
})
