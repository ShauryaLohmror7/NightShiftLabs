import assert from "node:assert/strict"
import test from "node:test"
import { GET } from "../../app/api/runs/[id]/events/route"

const context = { params: Promise.resolve({ id: "local-run" }) }

test("reconnect proxy sends applied sequence and streams data without buffering", async t => {
  const frame = 'id: 5\ndata: {"sequence":5}\n\n'
  const upstream = t.mock.method(globalThis, "fetch", async () =>
    new Response(frame, { headers: { "Content-Type": "text/event-stream" } }))
  const response = await GET(new Request("http://localhost/api/runs/local-run/events?after=4"), context)
  const [url, options] = upstream.mock.calls[0].arguments
  assert.equal(new URL(String(url)).pathname, "/api/runs/local-run/events")
  assert.equal(new Headers(options?.headers).get("Last-Event-ID"), "4")
  assert.equal(response.headers.get("X-Accel-Buffering"), "no")
  assert.equal(await response.text(), frame)
})

test("native reconnect header takes priority and invalid cursors never reach upstream", async t => {
  const upstream = t.mock.method(globalThis, "fetch", async () => Response.json({}, { status: 404 }))
  const response = await GET(new Request("http://localhost/events?after=1", { headers: { "Last-Event-ID": "8" } }), context)
  assert.equal(response.status, 404)
  assert.equal(new Headers(upstream.mock.calls[0].arguments[1]?.headers).get("Last-Event-ID"), "8")
  const invalid = await GET(new Request("http://localhost/events?after=-1"), context)
  assert.equal(invalid.status, 422)
  assert.equal(upstream.mock.callCount(), 1)
})

test("offline upstream produces an actionable unavailable envelope", async t => {
  t.mock.method(globalThis, "fetch", async () => { throw new Error("offline") })
  const response = await GET(new Request("http://localhost/events"), context)
  assert.equal(response.status, 503)
  assert.equal((await response.json()).code, "unavailable")
})
