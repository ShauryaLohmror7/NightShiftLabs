import assert from "node:assert/strict"
import test from "node:test"
import type { ExecutionEvent, LabState } from "../client/contracts.generated"
import { applyWorkcellEvent, applyWorkcellTransport, createWorkcell, describeWorkcellEvent, replayWorkcell, selectInstrumentOperation, selectWorkcell } from "./index"

const base = Date.parse("2026-12-01T10:00:00Z")
const time = (offset: number) => new Date(base + offset).toISOString()
const source = "local_mock"
const runId = "fixture"
const start = () => createWorkcell(runId, source, { staleAfterMs: 2000 })
const initial = {
  plate_locations: { tray: "IN_2", other: "STX_C1_L1" },
  resource_states: { "robot.pose": "SAFE_IN_2", "robot.gripper": "empty", "robot.homed": true, "reader.carrier": "extended" },
}
function event(sequence: number, offset: number, kind: string, snapshot: Partial<LabState> = {},
  payload: ExecutionEvent["payload"] = {}, identity: Partial<Pick<ExecutionEvent, "plate_id" | "action_id" | "device_id">> = {}): ExecutionEvent {
  const event_id = "fixture-" + sequence
  const state: LabState = {
    ...initial, connection: "connected", timestamp: time(offset), source, evidence_ids: ["inventory", event_id], ...snapshot,
  }
  return {
    run_id: runId, source, event_id, ...identity, sequence, timestamp: time(offset), plan_version: "v1", kind,
    payload: kind === "lab_state.observed" ? state : { ...payload, state },
  }
}
const robot = { plate_id: "tray", action_id: "carry-tray", device_id: "robot" }
const stx = { plate_id: "other", action_id: "unload-slot", device_id: "stx" }
const reservation = event(2, 100, "workcell.transfer.started", {}, { mover: "robot", from: "IN_2", to: "OUT_2" }, robot)
const secondReservation = event(3, 100, "workcell.transfer.started", {}, { mover: "stx", from: "STX_C1_L1", to: "STX_TRANSFER" }, stx)
const completion = event(4, 400, "workcell.transfer.completed", {
  plate_locations: { ...initial.plate_locations, tray: "OUT_2" },
  resource_states: { ...initial.resource_states, "robot.pose": "SAFE_OUT_2" },
}, { start_event_id: reservation.event_id, history: { plate: "tray", from: "IN_2", to: "OUT_2", at: time(320) } }, robot)
const checkpoint = event(1, 0, "workcell.reconciled")
const log = [checkpoint, reservation, secondReservation, completion]
const replay = (events: ExecutionEvent[], offset: number, cursor = Infinity) =>
  replayWorkcell(events, runId, source, cursor, base + offset, { staleAfterMs: 2000 })

test("A08 concurrent reservations have independent lifetimes and cannot place or grip a plate", () => {
  const during = replay(log, 100)
  assert.deepEqual(during.activities.map(a => [a.plateId, a.to]), [["tray", "OUT_2"], ["other", "STX_TRANSFER"]])
  assert.deepEqual(during.plates.map(p => p.status), ["pending", "pending"])
  assert.equal(during.gripper.value, null)
  assert.equal(during.robot.location, null)
  assert.deepEqual(during.transfers, [])
  const after = replay(log, 400)
  assert.equal(after.robot.location, "OUT_2")
  assert.equal(after.gripper.status, "unknown")
  assert.deepEqual(after.activities.map(a => a.plateId), ["other"])
  assert.deepEqual(after.plates.map(p => p.location), ["OUT_2", null])
  const [move] = after.transfers
  assert.deepEqual([move.plateId, move.from.eventId, move.from.location, move.to.eventId, move.to.location, move.to.atMs],
    ["tray", checkpoint.event_id, "IN_2", completion.event_id, "OUT_2", base + 320])
  assert.equal(after.plates[0].samples.at(-1)?.atMs, base + 400)
  assert.deepEqual(replay(log, 100), during)
  assert.deepEqual(replay(log, 100, 2).activities.map(a => a.plateId), ["tray"])
})

test("a partial export with a completion gives one endpoint and no arrow or robot pose", () => {
  const partial = replay([completion], 400)
  assert.equal(partial.plates[0].location, "OUT_2")
  assert.deepEqual(partial.transfers, [])
  assert.equal(partial.robot.location, null)
})

test("concurrent resource observations preserve each field's evidence and expire independently of other traffic", () => {
  const observations = { "bioshake.idle": false, "hettich.standstill": false }
  const simultaneous = event(2, 100, "workcell.resources.observed", {
    resource_states: { ...initial.resource_states, ...observations },
  }, { resources: observations })
  const history = [checkpoint, simultaneous]
  const atStart = replay(history, 100)
  const resource = (frame: typeof atStart, key: string) => frame.resources.find(field => field.key === key)
  for (const key of Object.keys(observations)) {
    assert.equal(resource(atStart, key)?.value, false)
    assert.equal(resource(atStart, key)?.evidence?.eventId, simultaneous.event_id)
  }
  const aged = replay(history, 2000)
  assert.equal(aged.connection, "connected")
  assert.equal(resource(aged, "reader.carrier")?.status, "stale")
  assert.equal(resource(aged, "reader.carrier")?.value, null)
  assert.equal(aged.gripper.status, "stale")
  assert.equal(aged.plates[0].status, "stale")
  assert.equal(resource(aged, "hettich.standstill")?.status, "observed")
  const newReader = { "reader.carrier": "retracted" }
  const observedReader = event(3, 2100, "workcell.resources.observed", { resource_states: newReader }, { resources: newReader })
  let state = history.reduce(applyWorkcellEvent, start())
  state = applyWorkcellEvent(applyWorkcellTransport(state, "reconnecting"), observedReader)
  const frame = selectWorkcell(state, { nowMs: base + 2100 })
  assert.equal(resource(frame, "reader.carrier")?.value, "retracted")
  assert.equal(frame.plates[0].location, null)
  assert.equal(frame.gripper.value, null)
})

test("lost, uncertain, null or unobserved values cannot bridge two locations", () => {
  const recovered = event(4, 300, "workcell.reconciled", { plate_locations: { tray: "OUT_2" }, resource_states: {} })
  for (const loss of [
    event(3, 200, "workcell.transfer.uncertain", { connection: "stale" }, { start_event_id: reservation.event_id }, robot),
    event(3, 200, "connection.disconnected", { connection: "disconnected" }),
    event(3, 200, "lab_state.observed", { plate_locations: { tray: null } }),
  ]) {
    const history = [checkpoint, reservation, loss, recovered]
    assert.equal(replay(history, 200).plates[0].location, null)
    const frame = replay(history, 300)
    assert.deepEqual(frame.transfers, [])
    assert.deepEqual(frame.activities, [])
    assert.equal(frame.robot.location, null)
    assert.equal(frame.gripper.status, "unknown")
    assert.equal(frame.plates[0].samples.length, 1)
  }
})

test("A08 redacted or inconsistent snapshots suppress current values and preserve prior evidence", () => {
  for (const bad of [
    { ...completion, payload: { start_event_id: reservation.event_id } },
    { ...completion, payload: { ...completion.payload, history: { plate: "other", from: "IN_2", to: "OUT_2", at: time(300) } } },
    event(4, 400, "workcell.resources.observed", {}, { resources: { "reader.carrier": "retracted" } }),
    event(4, 400, "workcell.reconciled", { evidence_ids: ["some-other-event"] }),
  ]) {
    const frame = replay([...log.slice(0, 3), bad], 400)
    assert.equal(frame.connection, "invalid")
    assert.equal(frame.plates[0].lastObserved?.eventId, checkpoint.event_id)
    assert.equal(frame.plates[0].location, null)
    assert.deepEqual(frame.transfers, [])
    assert.deepEqual(frame.activities, [])
  }
})

test("A15 operator and reader records describe the evidence without establishing a current location or operation", () => {
  const kinds = ["operator_barcode", "resume_intent", "resumed", "reader_measurement", "operator.prompt_logged", "unpublished.event"]
  const history = kinds.map((kind, i) => ({
    ...event(i + 1, i, kind), payload: { barcode: "sample", to: "READER", readings: { A1: 0.1 } },
  }))
  const frame = replay(history, 5)
  assert.deepEqual(history.map(describeWorkcellEvent), [
    "Operator barcode observation", "Operator response submitted", "Workflow resumed", "Instrument measurement", "Operator prompt", "unpublished.event",
  ])
  assert.equal(frame.connection, "pending")
  assert.deepEqual(frame.resources, [])
  assert.deepEqual(frame.plates, [])
  assert.deepEqual(frame.transfers, [])
})

test("same-snapshot changes produce separate arrows for the two plate IDs on the platform replay clock", () => {
  const prior = event(1, 0, "lab_state.observed")
  const next = event(2, 100, "lab_state.observed", { plate_locations: { tray: "BIOSHAKE", other: "STX_TRANSFER" } })
  const platformLog = [prior, next].map(e => ({
    ...e, source: "platform" as const, payload: { ...e.payload, source: "platform" },
  }))
  const frame = replayWorkcell(platformLog, runId, "platform", 2, base + 100)
  assert.equal(frame.replay, true)
  assert.equal(frame.source, "platform")
  assert.equal(frame.robot.location, "IN_2")
  assert.equal(frame.gripper.value, "empty")
  assert.deepEqual(frame.transfers.map(t => [t.plateId, t.from.location, t.to.location]), [
    ["tray", "IN_2", "BIOSHAKE"], ["other", "STX_C1_L1", "STX_TRANSFER"],
  ])
})

test("fresh pose evidence during a reservation has its own timestamp, and a quiet reservation eventually expires", () => {
  const moved = { "robot.pose": "SAFE_READER", "robot.gripper": null }
  const position = event(3, 500, "workcell.resources.observed", { resource_states: moved }, { resources: moved })
  const history = [checkpoint, reservation, position]
  const frame = replay(history, 500)
  assert.equal(frame.robot.location, "READER")
  assert.equal(frame.robot.lastObserved?.eventId, position.event_id)
  assert.equal(frame.gripper.status, "unknown")
  assert.equal(frame.plates[0].status, "pending")
  assert.equal(replay(history, 2100).plates[0].status, "stale")
  assert.equal(replay(history, 2100).activities.length, 0)
})

test("indexed playback produces the same provenance, endpoints and evidence as a replay prefix", () => {
  const indexed = log.reduce(applyWorkcellEvent, start())
  const frame = selectWorkcell(indexed, { nowMs: base + 410, replay: true })
  assert.deepEqual(frame, replay(log, 410))
  assert.equal(selectWorkcell(indexed, { nowMs: base + 410 }).replay, false)
})

function emitted(sequence: number, offset: number, kind: string, deviceId: string,
  payload: ExecutionEvent["payload"], plateId?: string): ExecutionEvent {
  return {
    sequence, run_id: runId, source, timestamp: time(offset), kind, device_id: deviceId, plate_id: plateId,
    plan_version: "v1", event_id: "instrument-" + sequence, payload,
  }
}

test("structured instrument calls overlap across devices and end on completion or interruption", () => {
  const mixing = { operation: "timed shake" }
  const heating = { operation: "prewarm and observe temperature" }
  const log = [
    emitted(1, 0, "instrument.operation.started", "shaker-id", mixing),
    emitted(2, 0, "instrument.operation.started", "centrifuge-id", heating),
    emitted(3, 10, "instrument.operation.completed", "shaker-id", { ...mixing, duration_s: 0.01 }),
    emitted(4, 20, "instrument.operation.interrupted", "centrifuge-id", { ...heating, duration_s: 0.02, error_type: "RuntimeError" }),
  ]
  assert.deepEqual([...replay(log, 0).operationsByDevice.keys()], ["shaker-id", "centrifuge-id"])
  assert.equal(selectInstrumentOperation(log[2])?.durationSeconds, 0.01)
  assert.equal(selectInstrumentOperation(log[3])?.kind, "instrument.operation.interrupted")
  assert.equal(selectInstrumentOperation(log[0])?.durationSeconds, null)
  assert.deepEqual(replay(log, 0).operations.map(op => op.operation), [mixing.operation, heating.operation])
  assert.deepEqual(replay(log, 10).operations.map(op => op.deviceId), ["centrifuge-id"])
  assert.deepEqual(replay(log, 20).operations, [])
  assert.deepEqual(replay(log, 0).plates, [])
  assert.deepEqual(replay(log, 2000, 2).operations, [])
  assert.deepEqual(replay([log[3]], 20).operations, [])
})

test("sparse resource and placement observations use independent timestamps; delayed receipts cannot undo uncertainty", () => {
  const reader = emitted(2, 100, "workcell.resources.observed", "reader-id", { resources: { "reader.carrier": "retracted" } })
  const placed = emitted(3, 80, "plate.location.observed", "arm-id", { from: "IN_2", to: "READER", mover: "robot" }, "tray")
  const log = [checkpoint, reader, placed]
  const frame = replay(log, 100)
  assert.equal(frame.resources.find(r => r.key === "reader.carrier")?.value, "retracted")
  assert.equal(frame.plates[0].location, "READER")
  assert.equal(frame.plates[0].lastObserved?.atMs, base + 80)
  assert.equal(frame.plates[0].samples.at(-1)?.atMs, base + 100)
  assert.equal(frame.transfers[0].from.eventId, checkpoint.event_id)
  assert.equal(frame.transfers[0].to.eventId, placed.event_id)
  assert.equal(frame.robot.location, "IN_2")
  const uncertain = emitted(4, 120, "plate.location.uncertain", "arm-id", { from: "READER", to: "OUT_2" }, "tray")
  const late = { ...placed, event_id: "late", sequence: 5 }
  const lost = replay([...log, uncertain, late], 120)
  assert.equal(lost.plates[0].status, "unknown")
  assert.equal(lost.plates[1].location, "STX_C1_L1")
  assert.equal(lost.gripper.value, null)
  assert.equal(lost.robot.location, null)
  assert.equal(lost.transfers.length, 1)
  const receiptOnly = replay([placed], 80)
  assert.deepEqual(receiptOnly.transfers, [])
  const [receipt] = receiptOnly.placementReceipts
  assert.deepEqual([receipt.from, receipt.to, receipt.plateId, receipt.mover, receipt.evidence.eventId],
    ["IN_2", "READER", "tray", "robot", placed.event_id])
  assert.equal(receiptOnly.robot.location, null)
  assert.equal(receiptOnly.gripper.value, null)
})

test("late starts and pre-disconnect receipts cannot revive completed operations or lost positions", () => {
  const operation = { operation: "timed shake" }
  const done = emitted(1, 200, "instrument.operation.completed", "device", { ...operation, duration_s: 0.1 })
  const lateStart = emitted(2, 100, "instrument.operation.started", "device", operation)
  assert.deepEqual(replay([done, lateStart], 200).operations, [])
  const lost = event(2, 80, "connection.disconnected")
  const fresh = emitted(3, 300, "instrument.operation.started", "device", operation)
  const latePlacement = emitted(4, 90, "plate.location.observed", "arm", { from: "IN_2", to: "OUT_1" }, "tray")
  const restored = replay([checkpoint, lost, fresh, latePlacement], 300)
  assert.deepEqual(restored.operations.map(op => op.operation), ["timed shake"])
  assert.equal(restored.plates[0].location, null)
  assert.deepEqual(restored.transfers, [])
})

test("authentic Level 6 inventory, overlapping SDK operations and the two accounts of its first transfer", async () => {
  const { readFile } = await import("node:fs/promises")
  const path = "../../../evidence/platform/level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json"
  const { events }: { events: ExecutionEvent[] } = JSON.parse(await readFile(new URL(path, import.meta.url), "utf8"))
  const { indexRecording } = await import("../../app/lab/recording")
  const recording = indexRecording({ run: events[0].run_id, source: "platform", events })
  const at = (i: number) => selectWorkcell(recording.stateAt(i - 1), { nowMs: recording.times[i - 1], replay: true })
  const plate = (sequence: number, id: string) => at(sequence).plates.find(p => p.id === id)
  assert.equal(plate(7, "P1")?.location, "IN_1")
  assert.equal(plate(7, "CW")?.location, "IN_2")
  assert.equal(at(7).robot.location, null)
  assert.equal(at(17).resources.find(r => r.key === "stx.target_co2_percent")?.value, 5)
  assert.equal(plate(24, "P1")?.status, "pending")
  assert.equal(at(24).activities[0].to, null)
  assert.deepEqual(at(26).operations.map(op => op.operation), ["transfer plate", "prewarm and observe temperature"])
  assert.deepEqual(at(27).operations.map(op => op.operation), ["transfer plate"])
  assert.equal(plate(29, "P1")?.location, "BIOSHAKE")
  assert.equal(plate(29, "CW")?.lastObserved?.sequence, 7)
  assert.equal(at(29).robot.location, null)
  assert.equal(at(29).activities.length, 0)
  assert.equal(at(30).robot.location, "BIOSHAKE")
  assert.equal(at(30).transfers.length, 1)
  assert.equal(at(30).placementReceipts.length, 2)
  assert.equal(at(30).robot.lastObserved?.atMs, Date.parse(events[29].timestamp))
})
