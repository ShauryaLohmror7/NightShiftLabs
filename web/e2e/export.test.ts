import assert from "node:assert/strict"
import { mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { test } from "node:test"
import { exportRecording } from "./export"
import { readRecording } from "../src/client/replay"
import { wire } from "../src/client/wire"
import example from "../../contracts/v1/fixtures/ExecutionEvent.json"

test("export a public, offline excerpt and reimport it through the production decoder", async t => {
  const temp = await mkdtemp(join(tmpdir(), "nightshift-export-"))
  t.after(() => rm(temp, { recursive: true, force: true }))
  const input = join(temp, "sanitizer-test.jsonl")
  const output = join(temp, "output")
  // Synthetic sanitizer test only. Use a temporary directory, never publish this file.
  const row = { ...example, source: "platform", kind: "result.logged", payload: {
    sdk_run_id: "sanitizer-test", arbitrary: "private-marker", message: 'RESULT {"plate":"private-marker","readings":{"A1":0,"H12":0.012,"private-marker":4}}',
  } }
  await writeFile(input, JSON.stringify(row))
  await exportRecording("platform", input, output, "sanitizer-test")
  const body = await readFile(join(output, "events.jsonl"), "utf8")
  const html = await readFile(join(output, "index.html"), "utf8")
  assert.doesNotMatch(body + html, /private-marker/)
  assert.match(html, /Platform simulation recording/)
  const [event] = await readRecording(new File([body], "recording.jsonl"), wire("ExecutionEvent"))
  assert.equal(event.event_id, row.event_id)
  assert.deepEqual(event.payload, { sdk_run_id: "sanitizer-test", readings: { A1: 0, H12: 0.012 } })
  await assert.rejects(exportRecording("platform", input, output, "sanitizer-test"), { code: "EEXIST" })
})

test("reject a source mismatch, unbound SDK ID, repeated frame and sequence gap before publishing", async t => {
  const temp = await mkdtemp(join(tmpdir(), "nightshift-export-"))
  t.after(() => rm(temp, { recursive: true, force: true }))
  const input = join(temp, "test.json")
  const output = join(temp, "rejected")
  await writeFile(input, JSON.stringify(example))
  await assert.rejects(exportRecording("platform", input, output, "sanitizer-test"), /source/)
  await writeFile(input, JSON.stringify({ ...example, source: "platform" }))
  await assert.rejects(exportRecording("platform", input, output, "sanitizer-test"), /SDK run ID/)
  for (const second of [{ ...example, sequence: 2 }, { ...example, sequence: 3, event_id: "second" }]) {
    await writeFile(input, JSON.stringify([example, second]))
    await assert.rejects(exportRecording("local_mock", input, output), /repeats|sequence/)
  }
  await assert.rejects(stat(output), { code: "ENOENT" })
})
