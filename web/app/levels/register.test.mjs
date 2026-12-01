import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { test } from "node:test"
import { JSDOM } from "jsdom"
import React from "react"

const dom = new JSDOM("<main></main>", { url: "http://localhost/levels" })
globalThis.window = dom.window
globalThis.document = dom.window.document
globalThis.self = dom.window
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { createRoot } = await import("react-dom/client")
const require = createRequire(import.meta.url)
require.extensions[".css"] = module => { module.exports = {} }
const { CaptureView } = require("./[level]/[id]/view.tsx")
const Levels = require("./page.tsx").default
const { ConnectorInventory } = require("./inventory.tsx")

test("the register and detail keep the recording identity and expose its original result", async t => {
  const host = document.querySelector("main")
  const root = createRoot(host)
  t.after(() => React.act(() => root.unmount()))
  const base = { source: "platform", platform_run_id: "fixture-33", run_id: "local-4", plan_version: "v2",
    status: "completed", verification: "unverified", end_time: null,
    event_window: { earliest_at: null, latest_at: null, span_s: null } }
  const doc = { ...base, level: 4, events: [], timeline: [], reported_result: { inspected: false, mean: 0 } }
  const rows = Array.from({ length: 8 }, (_, i) => ({
    level: i + 1, title: "Test protocol", purpose: "", workflows: [], development: null, unreadable_development: false,
    captures: i === 3 ? [{ ...base, event_count: 0, has_result: true }] : [], unreadable_captures: 0,
  }))
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(options.method, "GET")
    if (path === "/api/platform/inventory") return Response.json({ inventory: null })
    if (path === "/api/levels") return Response.json({ levels: rows })
    assert.equal(path, "/api/levels/4/captures/fixture-33")
    return Response.json(doc)
  })
  await React.act(async () => root.render(React.createElement(Levels)))
  assert.match(host.textContent, /1 \/ 8 levels with a recorded completion/)
  assert.equal(host.querySelector('a[href="/levels/4/fixture-33"]')?.textContent, "fixture-33")
  assert.equal(host.querySelectorAll('a[href="/lab?level=4&capture=fixture-33"]').length, 1)
  await React.act(async () => root.render(React.createElement(CaptureView, { level: "4", id: "fixture-33" })))
  assert.equal(host.querySelector('a[href="/reports?level=4&capture=fixture-33"]')?.textContent, "View report")
  assert.match(host.textContent, /Scientific verdictunverified/)
  assert.match(host.textContent, /Full run durationUnknown/)
  assert.match(host.textContent, /Local run IDlocal-4/)
  assert.deepEqual(JSON.parse(host.querySelector("pre").textContent), doc.reported_result)
})

test("the assigned connector lookup record preserves its own observation clock and PF400 lookup failure", async t => {
  const host = document.querySelector("main")
  const root = createRoot(host)
  t.after(() => React.act(() => root.unmount()))
  const path = "../../../evidence/platform/inventory/2026-12-01T12-40-26.164570+00-00.json"
  const inventory = JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"))
  let calls = 0
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/api/platform/inventory")
    assert.equal(options.method, "GET")
    calls++
    return Response.json({ inventory })
  })
  await React.act(async () => root.render(React.createElement(ConnectorInventory, { revision: 0 })))
  await React.act(async () => { await new Promise(resolve => setTimeout(resolve, 10)) })
  assert.equal(calls, 1)
  assert.equal(host.querySelector("time").dateTime, inventory.observed_at)
  assert.equal(host.querySelectorAll("li").length, 6)
  assert.match(host.textContent, /5 of 6 service lookups succeeded/)
  const pf400 = Array.from(host.querySelectorAll("li")).find(row => row.textContent.includes("PF400"))
  assert.match(pf400.textContent, /Lookup failed · ExecutionError/)
})
