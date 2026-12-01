import assert from "node:assert/strict"
import { readdirSync, readFileSync } from "node:fs"
import test from "node:test"
import { isModelName, wire } from "./wire"
import { api } from "./api"

const fixtures = new URL("../../../contracts/v1/fixtures/", import.meta.url)
for (const filename of readdirSync(fixtures).filter(name => name.endsWith(".json"))) {
  const name = filename.slice(0, -5)
  test(`accepts canonical ${name} fixture and rejects extra wire properties`, () => {
    assert.ok(isModelName(name))
    const value = JSON.parse(readFileSync(new URL(filename, fixtures), "utf8"))
    assert.deepEqual(wire(name)(value), value)
    assert.throws(() => wire(name)({ ...value, extraneous: true }))
  })
}

test("operator response forwards the form identity, explicit false and idempotency key", async t => {
  const response = { run_id: "r", plan_version: "v1", source: "local_mock", status: "running", pending_form: null }
  const mock = t.mock.method(globalThis, "fetch", async () => Response.json(response))
  assert.deepEqual(await api.respond("r", "f", { confirmed: false }, "answer-1"), response)
  const [url, options] = mock.mock.calls[0].arguments
  assert.equal(url, "/api/runs/r/operator-responses")
  assert.equal(new Headers(options?.headers).get("Idempotency-Key"), "answer-1")
  assert.deepEqual(JSON.parse(String(options?.body)), { form_id: "f", answers: { confirmed: false } })
})

test("a missing pending-form field cannot be mistaken for an idle operator console", async t => {
  t.mock.method(globalThis, "fetch", async () => Response.json({
    run_id: "r", plan_version: "v1", source: "local_mock", status: "awaiting_operator",
  }))
  await assert.rejects(api.run("r"), /object/)
})
