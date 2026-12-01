import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"
import { JSDOM } from "jsdom"
import React from "react"
import spec from "../../../contracts/v1/fixtures/ExperimentSpec.json" with { type: "json" }
import { api } from "../../src/client/api.ts"
import { ScheduleDesk } from "./schedule-desk.tsx"

test("fixture and persisted B02 experiment render through the same scheduler, with resource selection and retry", async t => {
  const temp = mkdtempSync(join(tmpdir(), "schedule-test-"))
  t.after(() => rmSync(temp, { recursive: true, force: true }))
  const dom = new JSDOM("<main></main>", { url: "http://localhost/schedule" })
  Object.assign(globalThis, { window: dom.window, document: dom.window.document, self: dom.window, IS_REACT_ACT_ENVIRONMENT: true })
  const { createRoot } = await import("react-dom/client")
  const root = createRoot(document.querySelector("main"))
  t.after(async () => { await React.act(async () => root.unmount()); dom.window.close() })
  const requests = []
  let unavailable = false
  t.mock.method(globalThis, "fetch", async (path, init) => {
    requests.push([init.method, path])
    if (unavailable && path.includes("/schedule?")) return Response.json({ code: "unavailable", message: "Scheduling unavailable" }, { status: 503 })
    const child = spawnSync(process.env.SCHEDULE_PYTHON || "python3", [join(import.meta.dirname, "test-support/asgi.py"), join(temp, "db.sqlite3")], {
      input: JSON.stringify([init.method, path, init.body ? JSON.parse(init.body) : null]), encoding: "utf8",
    })
    assert.equal(child.status, 0, child.stderr)
    const { body, status } = JSON.parse(child.stdout)
    return Response.json(body, { status })
  })
  async function mount(experiment) {
    await React.act(async () => root.render(React.createElement(ScheduleDesk, { key: experiment, experiment, version: "" })))
  }
  await mount("")
  assert.match(document.body.textContent, /LOCAL MOCK · FIXTURE/)
  assert.equal(requests.length, 0)

  const experiment = await api.createExperiment(spec.protocol_text, "local_mock")
  await api.plan(experiment.experiment_id)
  requests.length = 0
  unavailable = true
  await mount(experiment.experiment_id)
  assert.match(document.querySelector("[role=alert]").textContent, /Scheduling unavailable/)
  assert.equal(document.querySelector("table"), null)
  unavailable = false
  await React.act(async () => document.querySelector(".schedule-refresh").click())
  assert.match(document.body.textContent, /Estimated timeline/)
  assert.doesNotMatch(document.querySelector(".schedule-source").textContent, /FIXTURE/)
  assert.ok(document.querySelector(".schedule-source").textContent.includes(experiment.experiment_id))
  const select = document.querySelector("select")
  await React.act(async () => {
    select.value = "reader"
    select.dispatchEvent(new dom.window.Event("change", { bubbles: true }))
  })
  assert.equal(document.querySelectorAll("tbody th[scope=row]").length, 2)
  assert.ok(requests.every(([method, path]) => method === "GET" && path.startsWith("/api/experiments/" + experiment.experiment_id)))
})
