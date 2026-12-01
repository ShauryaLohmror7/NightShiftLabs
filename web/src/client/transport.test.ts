import assert from "node:assert/strict"
import test from "node:test"
import { ApiError, request } from "./transport.ts"

test("rejects foreign paths before fetch", async () => {
  for (const path of ["https://example.org/api/runs", "//example.org/api/x", "/api/../secrets"]) {
    await assert.rejects(request(path, String), /same-origin/)
  }
})
test("request decodes data and preserves typed errors", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async () => Response.json({ id: "local" }))
  const id = await request("/api/experiments", body => {
    assert.ok(body && typeof body === "object" && "id" in body)
    return body.id
  }, { method: "POST", body: { protocol: "abc" } })
  assert.equal(id, "local")
  assert.equal(fetchMock.mock.calls[0].arguments[1]?.credentials, "same-origin")
  fetchMock.mock.mockImplementation(async () => Response.json({ code: "invalid_input", message: "Invalid" }, { status: 422 }))
  await assert.rejects(request("/api/runs", String), (err: unknown) =>
    err instanceof ApiError && err.status === 422 && err.code === "invalid_input" && err.message === "Invalid")
})
