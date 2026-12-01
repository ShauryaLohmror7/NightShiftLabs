import assert from "node:assert/strict"
import test from "node:test"
import { readRecording } from "./replay.ts"
import type { ExecutionEvent } from "./contracts.generated.ts"

const first: ExecutionEvent = { event_id: "one", run_id: "local", sequence: 4, timestamp: "2026-12-01T10:00:00Z",
  source: "local_mock", kind: "connection.stale", plan_version: "v1", payload: {} }
const next = { ...first, event_id: "two", sequence: 5 }
const decode = (x: unknown) => x as ExecutionEvent

test("partial JSONL recording preserves original provenance and sequence", async () => {
  const recording = new File([[first, next].map(e => JSON.stringify(e)).join("\n")], "run.jsonl")
  assert.deepEqual(await readRecording(recording, decode), [first, next])
})
test("rejects cross-run, gap and duplicate event IDs", async () => {
  for (const last of [{ ...next, run_id: "other" }, { ...next, sequence: 7 }, { ...next, event_id: first.event_id }]) {
    await assert.rejects(readRecording(new File([JSON.stringify([first, last])], "run.json"), decode))
  }
})
