import assert from "node:assert/strict"
import { beforeEach, afterEach, test } from "node:test"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { JSDOM } from "jsdom"
import React from "react"

const dom = new JSDOM("<body></body>", { url: "http://localhost/lab" })
global.window = global.self = dom.window
global.document = dom.window.document
global.IS_REACT_ACT_ENVIRONMENT = true
window.matchMedia = () => ({ matches: true, addEventListener() {}, removeEventListener() {} })
const load = createRequire(import.meta.url)
load.extensions[".css"] = module => { module.exports = {} }
const { default: MissionControl } = load("./monitor.tsx")
const { createRoot } = await import("react-dom/client")
const savedFetch = global.fetch
let root
const calls = []
let reply
const streams = []
class FixtureStream extends dom.window.EventTarget {
  closed = false
  constructor(url) { super(); this.url = url; streams.push(this) }
  close() { this.closed = true }
  deliver(e) { this.dispatchEvent(new dom.window.MessageEvent("message", { data: JSON.stringify(e) })) }
}
function observation(sequence, site, timestamp, source = "local_mock") {
  return { schema_version: "1", plan_version: "plan", run_id: "fixture-run", event_id: "fixture-" + sequence,
    sequence, timestamp, source, kind: "lab_state.observed", payload: { schema_version: "1", timestamp,
      connection: "connected", source, plate_locations: { sample: site }, resource_states: {}, evidence_ids: ["fixture-sensor"] } }
}
function mount(props = {}) {
  return React.act(async () => root.render(React.createElement(MissionControl, { invalid: false, ...props })))
}
async function click(label) {
  const button = [...document.querySelectorAll("button")].find(b => b.textContent === label)
  assert.ok(button && !button.disabled, "Missing enabled " + label)
  await React.act(async () => button.click())
}
async function upload(body) {
  const input = document.querySelector("input[type=file]")
  Object.defineProperty(input, "files", { configurable: true, value: [new File([body], "recording.json")] })
  await React.act(async () => input.dispatchEvent(new dom.window.Event("change", { bubbles: true })))
}
beforeEach(() => {
  document.body.innerHTML = "<main></main>"
  root = createRoot(document.querySelector("main"))
  streams.length = 0
  calls.length = 0
  global.EventSource = FixtureStream
  global.fetch = async (path, init) => {
    const method = init.method ?? "GET"
    calls.push([path, method])
    assert.equal(method, "GET")
    return Response.json(reply)
  }
})
afterEach(async () => {
  await React.act(async () => root.unmount())
  global.fetch = savedFetch
  delete global.EventSource
})
test("uploaded replay stays local, plays at selected speed, pauses, scrubs and handles invalid replacement", async () => {
  await mount()
  const t = Date.now()
  const events = [observation(8, "IN_1", new Date(t).toISOString()), observation(13, "READER", new Date(t + 1000).toISOString())]
  await upload(events.map(e => JSON.stringify(e)).join("\n"))
  assert.match(document.body.textContent, /Replay · Local mock · fixture-run/)
  assert.match(document.querySelector("dl").textContent, /sampleIN_1/)
  await click("Play")
  await click("Pause")
  const speed = document.querySelector("select:has(option[value='16'])")
  await React.act(async () => { speed.value = "16"; speed.dispatchEvent(new dom.window.Event("change", { bubbles: true })) })
  await click("Play")
  await React.act(async () => { await new Promise(resolve => setTimeout(resolve, 170)) })
  assert.match(document.querySelector("dl").textContent, /sampleREADER/)
  const slider = document.querySelector("input[type=range]")
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set.call(slider, "0")
    slider.dispatchEvent(new window.Event("input", { bubbles: true }))
  })
  assert.match(document.querySelector("dl").textContent, /sampleIN_1/)
  await upload("broken")
  assert.ok(document.querySelector("[role=alert]"))
  assert.equal(document.querySelector("dl"), null)
  assert.deepEqual(calls, [])
})
test("canonical capture starts at its first observed event and keeps its platform provenance", async () => {
  reply = { level: 4, platform_run_id: "capture", run_id: "fixture-run", source: "platform", status: "completed", plan_version: "plan",
    events: [observation(1, "STX_C1_L2", new Date(0).toISOString(), "platform")] }
  await mount({ level: "4", capture: "capture" })
  assert.deepEqual(calls, [["/api/levels/4/captures/capture", "GET"]])
  assert.match(document.body.textContent, /Replay · Platform simulation · capture · completed/)
  assert.match(document.querySelector("dl").textContent, /STX_C1_L2 · outside schematic/)
})
test("live run uses the receipt and SSE, clears markers on loss and closes SSE when leaving the run", async () => {
  reply = { run_id: "fixture-run", plan_version: "plan", source: "local_mock", status: "running", pending_form: null }
  await mount({ run: "fixture-run" })
  assert.deepEqual(calls, [["/api/runs/fixture-run", "GET"]])
  const stream = streams.at(-1)
  assert.equal(stream.url, "/api/runs/fixture-run/events?after=0")
  const event = observation(1, "BIOSHAKE", new Date().toISOString())
  await React.act(async () => stream.deliver(event))
  assert.match(document.querySelector("dl").textContent, /sampleBIOSHAKE/)
  await React.act(async () => stream.onerror())
  assert.match(document.querySelector("dl").textContent, /samplestale/)
  assert.equal(document.querySelector("input[type=file]"), null)
  await mount()
  assert.ok(stream.closed)
})
test("SDK rehearsal opens the original offline trace with its run identity and recorded clock", async () => {
  reply = JSON.parse(readFileSync(new URL("../../public/replays/local-sdk-transfer.json", import.meta.url), "utf8"))
  await mount()
  await click("Replay local SDK rehearsal")
  assert.ok(document.body.textContent.includes("Replay · Local mock · " + reply[0].run_id))
  const slider = document.querySelector("input[type=range]")
  assert.equal(Number(slider.max), reply.length - 1)
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set.call(slider, slider.max)
    slider.dispatchEvent(new window.Event("input", { bubbles: true }))
  })
  assert.ok(document.querySelector("ol").textContent.includes("#"+reply.at(-1).sequence))
  if (typeof load("../../src/workcell/index.ts").describeWorkcellEvent === "function") {
    const readings = document.querySelector("dl").textContent
    assert.match(readings, /sampleREADER/)
    assert.match(readings, /Gripperempty/)
    assert.match(readings, /PF400 carriageREADER/)
  } else {
    assert.match(document.body.textContent, /require the extended workcell selector/)
    assert.equal(document.querySelector("dl"), null)
  }
  assert.deepEqual(calls, [["/replays/local-sdk-transfer.json", "GET"]])
})
test("a Studio experiment and level without a run shows no unrelated rehearsal", async () => {
  await mount({ level: "4", experiment: "fixture-exp" })
  assert.match(document.body.textContent, /No run selected for experiment fixture-exp/)
  assert.doesNotMatch(document.body.textContent, /Replay local SDK rehearsal|Open redacted event file/)
  assert.deepEqual(calls, [])
})

test("native controller capture plays a sparse timeline without inventing robot state", async () => {
  reply = { level: 2, platform_run_id: "captured-run", run_id: null, plan_version: null, source: "platform",
    status: "completed", events: [], timeline: [
      { sequence: 4, kind: "remote_identity", observed_at: new Date(0).toISOString(), receipt: "started" },
      { sequence: 12, kind: "run_state", observed_at: new Date(50).toISOString(), status: "COMPLETED" },
    ] }
  await mount({ level: "2", capture: "captured-run" })
  assert.equal(document.querySelector("input[type=file]"), null)
  assert.match(document.body.textContent, /positions are unavailable in this controller timeline/)
  await click("Play")
  await React.act(async () => { await new Promise(resolve => setTimeout(resolve, 120)) })
  assert.match(document.querySelector("ol").textContent, /run_stateCOMPLETED#12/)
  assert.equal(document.querySelector("dl"), null)
})


test("controller reader measurement marks only its selected observation", async () => {
  reply = { level: 1, platform_run_id: "fixture-capture", run_id: null, plan_version: null,
    source: "platform", status: "completed", events: [], timeline: [
      { sequence: 11, kind: "remote_identity", observed_at: new Date(0).toISOString(), receipt: "started" },
      { sequence: 17, kind: "reader_measurement", observed_at: new Date(50).toISOString(), readings: { A1: 0 } },
    ] }
  await mount({ level: "1", capture: "fixture-capture" })
  assert.doesNotMatch(document.body.textContent, /Reader measurement · controller/)
  await click("Play")
  await React.act(async () => { await new Promise(resolve => setTimeout(resolve, 120)) })
  assert.match(document.body.textContent, /Reader measurement · controller #17/)
  assert.equal(document.querySelector("input[type=file]"), null)
})

function captureClock(t) {
  let scheduled
  const actual = globalThis.setTimeout
  t.mock.method(globalThis, "setTimeout", (callback, delay, ...args) => {
    if (delay !== 10_000) return actual(callback, delay, ...args)
    assert.equal(scheduled, undefined, "another poll is already scheduled")
    scheduled = callback
    return {}
  })
  return {
    pending: () => Boolean(scheduled),
    async poll() {
      const next = scheduled
      assert.ok(next, "expected a scheduled next read")
      scheduled = undefined
      await React.act(async () => { await next() })
    },
  }
}
function exportRows(sequences, status = "running", canonical = true) {
  const timeline = sequences.map(sequence => ({
    sequence, kind: "run_state", observed_at: new Date(sequence * 1000).toISOString(),
    status: "RUNNING",
  }))
  const events = canonical ? timeline.map((row, i) => ({
    schema_version: "1", plan_version: "plan", run_id: "fixture-run", event_id: "event-" + i,
    sequence: i + 1, timestamp: row.observed_at, source: "platform", kind: row.kind,
    payload: { controller_sequence: row.sequence, status: row.status },
  })) : []
  return { level: 4, platform_run_id: "capture", run_id: "fixture-run", plan_version: "plan",
    source: "platform", status, events, timeline }
}
async function scrubFrame(index) {
  const slider = document.querySelector("input[type=range]")
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set.call(slider, String(index))
    slider.dispatchEvent(new window.Event("input", { bubbles: true }))
  })
}

test("active canonical capture follows new receipts, preserves scrubbed time through outage and stops polling after terminal receipt", async t => {
  const clock = captureClock(t)
  reply = exportRows([4, 7])
  await mount({ level: "4", capture: "capture" })
  const follow = [...document.querySelectorAll("button")].find(button => button.textContent === "Follow latest observation")
  const slider = document.querySelector("input[type=range]")
  assert.equal(follow.getAttribute("aria-pressed"), "true")
  assert.equal(slider.value, "1")
  reply = exportRows([4, 7, 9])
  await clock.poll()
  assert.equal(slider.value, "2")
  assert.match(document.querySelector("ol").textContent, /Event #3 · controller #9/)
  await scrubFrame(1)
  assert.equal(follow.getAttribute("aria-pressed"), "false")
  const playhead = document.querySelector("time[aria-label='Recorded playhead time']")
  const time = playhead.dateTime
  reply = exportRows([4, 7, 9, 13])
  await clock.poll()
  assert.equal(slider.max, "3")
  assert.equal(slider.value, "1")
  assert.equal(playhead.dateTime, time)
  const success = global.fetch
  global.fetch = async () => { throw new Error("network unavailable") }
  await clock.poll()
  assert.match(document.querySelector("[role=alert]").textContent, /Showing the last successful export.+network unavailable/)
  assert.equal(slider.value, "1")
  global.fetch = success
  reply = exportRows([4, 7, 9, 13, 18], "completed")
  await clock.poll()
  assert.equal(document.querySelector("[role=alert]"), null)
  assert.match(document.body.textContent, /Published terminal capture/)
  assert.equal(slider.value, "1")
  assert.equal(clock.pending(), false)
  await click("Follow latest observation")
  assert.equal(slider.value, "4")
  assert.match(document.querySelector("ol").textContent, /Event #5 · controller #18/)
})

test("sparse native receipts append and a mapped canonical upgrade keeps the manually selected controller observation", async t => {
  const clock = captureClock(t)
  reply = exportRows([4, 7], "awaiting_operator", false)
  await mount({ level: "4", capture: "capture" })
  reply = exportRows([4, 7, 11], "running", false)
  await clock.poll()
  const slider = document.querySelector("input[type=range]")
  assert.equal(slider.value, "2")
  await scrubFrame(1)
  reply = exportRows([4, 7, 11, 20], "running")
  await clock.poll()
  assert.equal(slider.value, "1")
  assert.match(document.querySelector("ol").textContent, /Event #2 · controller #7/)
  reply = exportRows([4, 7], "running")
  await clock.poll()
  assert.match(document.querySelector("[role=alert]").textContent, /conflicts with observations/)
  assert.equal(slider.max, "3")
  assert.equal(slider.value, "1")
})
