import assert from "node:assert/strict"
import test from "node:test"
import { selectWorkcell } from "../../src/workcell"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { armForGrip, carriageAnchor, stationAnchor } from "./geometry"
import { fileRecording, decodeCapture, indexRecording } from "./recording"
import { transferArrows, observedInstruments, type Frame } from "./projection"

function observation(sequence: number, location: string, timestamp: string): ExecutionEvent {
  return { event_id: "fixture-" + sequence, run_id: "mock", plan_version: "v1", sequence, timestamp,
    source: "local_mock", kind: "lab_state.observed", payload: { schema_version: "1", timestamp,
      connection: "connected", source: "local_mock", plate_locations: { tray: location },
      resource_states: { "robot.location": location }, evidence_ids: ["fixture-sensor"] } }
}

test("seek by event in either direction, across a checkpoint, with tied or out-of-order clocks", () => {
  const events = Array.from({ length: 150 }, (_, i) =>
    observation(i + 8, i % 2 ? "STX_TRANSFER" : "IN_2", new Date(5000 + i * 100).toISOString()))
  events[6] = observation(14, "IN_2", events[4].timestamp)
  const recording = indexRecording(fileRecording(events))
  assert.equal(recording.times[5], recording.times[6])
  assert.equal(recording.indexAt(recording.times[5]), 6)
  for (const i of [149, 0, 130, 5, 6, 148]) {
    const frame = selectWorkcell(recording.stateAt(i), { nowMs: recording.times[i] })
    assert.equal(frame.sequence, events[i].sequence)
    if (i !== 6) assert.equal(frame.robot.location, i % 2 ? "STX_TRANSFER" : "IN_2")
  }
})

test("capture provenance, identities and event continuity are validated before drawing", () => {
  const event = { ...observation(1, "IN_2", new Date(0).toISOString()), source: "platform" as const }
  const input = { level: 2, platform_run_id: "capture", run_id: "mock", source: "platform",
    status: "completed", plan_version: "v1", events: [event] }
  assert.equal(decodeCapture(input, "2", "capture").source, "platform")
  assert.equal(decodeCapture({ ...input, events: [] }, "2", "capture").events.length, 0)
  for (const patch of [{ level: 1 }, { platform_run_id: "other" }, { plan_version: "other" }, { run_id: "other" },
    { events: [event, {...event, event_id: "new", sequence: 1}] }, { events: [event, {...event, sequence: 2}] }]) {
    assert.throws(() => decodeCapture({ ...input, ...patch }, "2", "capture"))
  }
  assert.throws(() => fileRecording([event, {...event, source: "local_mock"}]))
})

test("draw the carriage at documented rail coordinates, independent of nest positions", () => {
  assert.deepEqual(carriageAnchor("HETTICH"), carriageAnchor("VSPIN_LOADER"))
  assert.notDeepEqual(stationAnchor("HETTICH"), stationAnchor("VSPIN_LOADER"))
  assert.equal(carriageAnchor("HOME"), null)
  assert.equal(carriageAnchor("VSPIN_BUCKET_1"), null)
  assert.notDeepEqual(armForGrip("open"), armForGrip("closed"))
})

test("arrows require a confirmed current endpoint and highlights require an observed instrument field", () => {
  const events = [observation(1, "IN_1", new Date(0).toISOString()), observation(2, "READER", new Date(100).toISOString())]
  const state = indexRecording(fileRecording(events)).stateAt(1)
  const frame: Frame = { ...selectWorkcell(state, { nowMs: 100 }),
    resources: [{ key: "reader.carrier", value: "extended", status: "observed" },
      { key: "bioshake.clamp", value: null, status: "stale" }],
    transfers: [{ plateId: "tray", from: { location: "IN_1", eventId: "one", sequence: 1 },
      to: { location: "READER", eventId: "two", sequence: 2 } }] }
  assert.equal(transferArrows(frame).length, 1)
  for (const patch of [{ plates: [] }, { sequence: 3 }, { connection: "stale" as const }]) {
    assert.equal(transferArrows({ ...frame, ...patch }).length, 0)
  }
  assert.deepEqual([...observedInstruments(frame)], ["reader"])
})

test("native redacted rows preserve sparse controller sequence and collection times", () => {
  const capture = { source: "platform", platform_run_id: "remote", level: 2, run_id: null, plan_version: null,
    status: "running", events: [], timeline: [
      { sequence: 3, kind: "remote_identity", observed_at: new Date(5000).toISOString(), receipt: "started" },
      { sequence: 9, kind: "run_state", observed_at: new Date(8000).toISOString(), status: "RUNNING" },
    ] }
  const native = indexRecording(decodeCapture(capture, "2", "remote"))
  assert.deepEqual(native.entries.map(e => e.sequence), [3,9])
  assert.deepEqual(native.times, [5000,8000])
  assert.equal(native.entries[1].event, undefined)
  const sparse = decodeCapture({ ...capture, timeline: [], events: [
    { ...observation(3, "IN_2", new Date(5000).toISOString()), source: "platform" },
    { ...observation(9, "READER", new Date(8000).toISOString()), source: "platform" },
  ] }, "2", "remote")
  assert.equal(indexRecording(sparse).stateAt(1).sequence, 9)
})

test("pairs independent replay and controller cursors only by explicit mapping", () => {
  const ms = (n: number) => new Date(n * 1000).toISOString()
  const events = [1, 2, 3].map((n) => ({ ...observation(n, "IN_1", ms(n)), kind: "reader_measurement", payload:
    n === 3 ? {} : { controller_sequence: n === 1 ? 4 : 7 } }))
  const timeline = [1, 4, 7].map(n => ({ sequence: n, observed_at: ms(n), kind: "reader_measurement" }))
  const result = indexRecording({ ...fileRecording(events), timeline })
  assert.deepEqual(result.entries.map(e => [e.sequence, e.native?.sequence]), [[1,4],[2,7],[3,undefined]])
  assert.deepEqual(result.unpairedRows.map(row => row.sequence), [1])
  assert.equal(result.stateAt(2).sequence, 3)
})
