import assert from "node:assert/strict"
import test from "node:test"
import { observe, type StreamStatus } from "./events.ts"

class MockStream extends EventTarget {
  onopen?: () => void
  onerror?: () => void
  closed = false
  close() { this.closed = true }
  event(sequence: number, run_id = "run") {
    this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify({ sequence, run_id }) }))
  }
}

test("reconnect uses the applied cursor; duplicates, gaps and wrong runs never update the view", t => {
  t.mock.timers.enable({ apis: ["setTimeout"] })
  const applied: number[] = [], urls: string[] = [], statuses: StreamStatus[] = []
  let current = new MockStream()
  const stop = observe({
    runId: "run", url: cursor => `/api/runs/run/events?after=${cursor}`, staleAfterMs: 2000,
    decode: body => {
      assert.ok(body && typeof body === "object" && "sequence" in body && "run_id" in body)
      assert.equal(typeof body.sequence, "number")
      return { sequence: Number(body.sequence), run_id: String(body.run_id) }
    },
    connect: url => { urls.push(url); current = new MockStream(); return current as unknown as EventSource },
    onEvent: event => applied.push(event.sequence), onStatus: s => statuses.push(s),
  })
  current.onopen?.()
  current.event(1)
  current.event(1)
  current.event(3)
  assert.ok(current.closed)
  t.mock.timers.tick(500)
  assert.deepEqual(urls, ["/api/runs/run/events?after=0", "/api/runs/run/events?after=1"])
  current.event(2)
  t.mock.timers.tick(2000)
  assert.equal(statuses.at(-1), "stale")
  current.event(3, "other")
  assert.equal(statuses.at(-1), "invalid")
  assert.deepEqual(applied, [1, 2])
  stop()
})

test("closing the view cancels reconnect", t => {
  t.mock.timers.enable({ apis: ["setTimeout"] })
  const stream = new MockStream()
  let attempts = 0
  const stop = observe({
    runId: "run", url: () => "/api/runs/run/events", staleAfterMs: 2000,
    decode: () => ({ run_id: "run", sequence: 1 }),
    connect: () => { attempts++; return stream as unknown as EventSource },
    onStatus: () => {}, onEvent: () => {},
  })
  stream.onerror?.()
  stop()
  t.mock.timers.tick(30000)
  assert.equal(attempts, 1)
})
