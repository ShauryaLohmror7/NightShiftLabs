import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { readFileSync } from "node:fs"
import test from "node:test"
import { observe } from "../../../web/src/client/events.ts"

const fixture = JSON.parse(readFileSync(new URL("../../../contracts/v1/fixtures/ExecutionEvent.json", import.meta.url)))
const render = `
import asyncio
from nightshift.events import stream_events
from nightshift.events.fixture import fixture_events_after

async def main():
    async for frame in stream_events(fixture_events_after, "fixture-run", follow=False):
        print(frame, end="")

asyncio.run(main())
`

test("browser subscriber consumes the Python SSE fixture with its original ID and provenance", { timeout: 5000 }, async t => {
  const frame = execFileSync(process.env.PYTHON ?? "python3", ["-c", render], { encoding: "utf8" })
  const url = "data:text/event-stream," + encodeURIComponent(frame)
  const statuses = []
  let frameId
  const received = await new Promise((resolve, reject) => {
    const stop = observe({
      runId: fixture.run_id,
      url: () => url,
      connect: address => {
        const stream = new EventSource(address)
        stream.addEventListener("message", event => { frameId = event.lastEventId })
        return stream
      },
      decode: value => value,
      onStatus: status => {
        statuses.push(status)
        if (status === "invalid") reject(new Error("Client rejected the event frame"))
      },
      onEvent: resolve,
      staleAfterMs: 45000,
    })
    t.after(stop)
  })
  assert.equal(frameId, String(fixture.sequence))
  assert.deepEqual(received, fixture)
  assert.ok(statuses.includes("connected"))
})
