import assert from "node:assert/strict"
import { test, beforeEach, afterEach } from "node:test"
import { join } from "node:path"
import { spawnSync } from "node:child_process"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { JSDOM } from "jsdom"
import React from "react"
import spec from "../../../contracts/v1/fixtures/ExperimentSpec.json" with { type: "json" }
import plan from "../../../contracts/v1/fixtures/WorkflowPlan.json" with { type: "json" }

const dom = new JSDOM("<!doctype html><body></body>", { url: "http://localhost/studio" })
global.window = dom.window
global.self = dom.window
global.document = dom.window.document
global.sessionStorage = dom.window.sessionStorage
global.IS_REACT_ACT_ENVIRONMENT = true

const { createRoot } = await import("react-dom/client")
process.env.TSX_TSCONFIG_PATH = join(import.meta.dirname, "tsconfig.test.json")
const { require: loadTsx } = await import("tsx/cjs/api")
const { Intake } = loadTsx("./intake.tsx", import.meta.url)
const { ExperimentReview } = loadTsx("./experiment-review.tsx", import.meta.url)
const experiment = { experiment_id: spec.experiment_id, protocol_text: spec.protocol_text, mode: "local_mock" }
const route = "/api/experiments/" + spec.experiment_id
const originalFetch = global.fetch
let root
let calls
let replies
let fixtureResponse
const fixtureCall = ["GET", "/api/fixtures/ExperimentSpec", undefined]

function reply(status, body) {
  return Response.json(body, { status })
}

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

function button(label) {
  const match = [...document.querySelectorAll("button")].find(node => node.textContent.trim() === label)
  assert.ok(match, "Missing button " + label)
  return match
}

async function click(label) {
  await React.act(async () => button(label).click())
}

async function mount(Component, props = {}) {
  await React.act(async () => root.render(React.createElement(Component, props)))
}

async function type(text) {
  const textarea = document.querySelector("textarea")
  const setter = Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value").set
  await React.act(async () => {
    setter.call(textarea, text)
    textarea.dispatchEvent(new dom.window.Event("input", { bubbles: true }))
  })
}

async function upload(file) {
  const input = document.querySelector("input[type=file]")
  Object.defineProperty(input, "files", { configurable: true, value: [file] })
  await React.act(async () => input.dispatchEvent(new dom.window.Event("change", { bubbles: true })))
}

beforeEach(() => {
  sessionStorage.clear()
  document.body.innerHTML = "<main></main>"
  root = createRoot(document.querySelector("main"))
  calls = []
  replies = []
  fixtureResponse = () => reply(200, spec)
  global.fetch = async (path, options) => {
    const call = [options.method, path, options.body ? JSON.parse(options.body) : undefined]
    calls.push(call)
    if (path === fixtureCall[1] && options.method === "GET") return fixtureResponse()
    const next = replies.shift()
    assert.ok(next, "Unexpected API call " + JSON.stringify(call))
    return next
  }
})

afterEach(async () => {
  await React.act(async () => root.unmount())
  global.fetch = originalFetch
  assert.equal(replies.length, 0, "Unused responses")
  assert.equal(calls.some(([, path]) => /execute|\/runs\//.test(path)), false)
})

test("uploaded protocol goes through intake, review, and planning with loading states", async () => {
  const creation = deferred()
  const planning = deferred()
  replies.push(creation.promise, reply(200, {
    ...experiment, spec: { ...spec, ambiguities: ["Which plate identifier?"] },
  }), reply(200, { versions: [] }), planning.promise)
  function Route() {
    const [id, setId] = React.useState(null)
    return id ? React.createElement(ExperimentReview, { id }) : React.createElement(Intake, { onCreated: setId })
  }
  await mount(Route)
  await upload(new File([spec.protocol_text], "instructions.md"))
  assert.equal(document.querySelector("textarea").value, spec.protocol_text)
  await click("Submit protocol")
  assert.match(document.body.textContent, /Submitting protocol…/)
  assert.equal(button("Submit protocol").matches(":disabled"), true)
  await React.act(async () => creation.resolve(reply(201, experiment)))
  assert.equal(document.querySelector("blockquote").textContent, spec.requirements[0].source.quote)
  assert.match(document.body.textContent, /carrier_retracted/)
  assert.match(document.body.textContent, /Which plate identifier\?/)
  await click("Create plan")
  assert.match(document.body.textContent, /Preparing plan…/)
  assert.equal(button("Create plan").disabled, true)
  await React.act(async () => planning.resolve(reply(201, plan)))
  assert.equal(document.querySelector(".primary").getAttribute("href"), "/plan?experiment=fixture-carrier&version=v1")
  assert.deepEqual(calls, [
    fixtureCall,
    ["POST", "/api/experiments", { protocol_text: spec.protocol_text, mode: "local_mock" }],
    ["GET", route, undefined], ["GET", route + "/versions", undefined], ["POST", route + "/plan", {}],
  ])
})

test("invalid upload and invalid typed input leave the draft editable without submitting", async () => {
  await mount(Intake, { onCreated: assert.fail })
  await type("Keep my original draft")
  await upload(new File(["binary"], "plate.pdf"))
  assert.match(document.querySelector("[role=alert]").textContent, /\.txt or .md/)
  assert.equal(document.querySelector("textarea").value, "Keep my original draft")
  await type("  \n")
  await click("Submit protocol")
  assert.match(document.querySelector("[role=alert]").textContent, /Enter protocol text/)
  await type("é".repeat(32769))
  await click("Submit protocol")
  assert.match(document.querySelector("[role=alert]").textContent, /64 KiB/)
  assert.deepEqual(calls, [fixtureCall])
})

test("a rejected intake can retry with the exact source text", async () => {
  const created = []
  const text = "  Record a reading.\n"
  replies.push(reply(503, { code: "busy", message: "Intake service unavailable." }),
    reply(201, { ...experiment, protocol_text: text }))
  await mount(Intake, { onCreated: id => created.push(id) })
  await type(text)
  await click("Submit protocol")
  assert.match(document.querySelector("[role=alert]").textContent, /Intake service unavailable/)
  await click("Retry submission")
  assert.deepEqual(created, [experiment.experiment_id])
  const post = ["POST", "/api/experiments", { protocol_text: text, mode: "local_mock" }]
  assert.deepEqual(calls, [fixtureCall, post, post])
})

for (const persisted of [false, true]) {
  test("planning retry reconciles " + (persisted ? "an existing version" : "an empty version history"), async () => {
    replies.push(reply(200, { ...experiment, spec }), reply(200, { versions: [] }),
      reply(503, { code: "unavailable", message: "Planner unavailable." }),
      reply(200, { versions: persisted ? [plan] : [] }))
    if (!persisted) replies.push(reply(201, plan))
    await mount(ExperimentReview, { id: experiment.experiment_id })
    await click("Create plan")
    assert.match(document.querySelector("[role=alert]").textContent, /Planner unavailable/)
    await click("Retry planning")
    assert.match(document.body.textContent, /Plan v1 is ready for review/)
    assert.equal(calls.filter(([method]) => method === "POST").length, persisted ? 1 : 2)
  })
}

test("unavailable requirements can refresh without generating a plan", async () => {
  replies.push(reply(200, { ...experiment, spec: null }), reply(200, { versions: [plan] }),
    reply(200, { ...experiment, spec }), reply(200, { versions: [plan] }))
  await mount(ExperimentReview, { id: experiment.experiment_id })
  assert.match(document.body.textContent, /Requirements will appear here/)
  await click("Refresh requirements")
  assert.equal(document.querySelector("blockquote").textContent, spec.requirements[0].source.quote)
  assert.ok(calls.every(([method]) => method === "GET"))
})

test("fixture service failure leaves a labelled bundled preview and an editable draft", async () => {
  fixtureResponse = () => reply(503, { code: "unavailable", message: "Fixture service unavailable." })
  await mount(Intake, { onCreated: assert.fail })
  assert.match(document.querySelector("aside").textContent, /Showing the bundled example/)
  assert.equal(document.querySelector("blockquote").textContent, spec.requirements[0].source.quote)
  await type("An independent draft")
  fixtureResponse = () => reply(200, spec)
  await click("Retry fixture")
  assert.match(document.querySelector("aside").textContent, /Local fixture/)
  assert.doesNotMatch(document.querySelector("aside").textContent, /unavailable/)
  assert.equal(document.querySelector("textarea").value, "An independent draft")
  assert.deepEqual(calls, [fixtureCall, fixtureCall])
})

test("failed planning still shows requirements saved by intake", async () => {
  replies.push(reply(200, { ...experiment, spec: null }), reply(200, { versions: [] }),
    reply(503, { code: "unavailable", message: "Planning unavailable." }), reply(200, { ...experiment, spec }))
  await mount(ExperimentReview, { id: experiment.experiment_id })
  await click("Create plan")
  assert.equal(document.querySelector("blockquote").textContent, spec.requirements[0].source.quote)
  assert.match(document.querySelector("[role=alert]").textContent, /Planning unavailable/)
  assert.equal(button("Retry planning").disabled, false)
})

test("B02 HTTP routes persist the submitted protocol and plan through SQLite", {
  skip: process.env.STUDIO_PYTHON ? false : "Set STUDIO_PYTHON to the integrated Python environment for B02/B04.",
}, async t => {
  const dir = mkdtempSync(join(tmpdir(), "studio-api-"))
  t.after(() => rmSync(dir, { recursive: true }))
  global.fetch = async (path, opts) => {
    const body = opts.body ? JSON.parse(opts.body) : null
    calls.push([opts.method, path, body])
    const result = spawnSync(process.env.STUDIO_PYTHON, ["-P", join(import.meta.dirname, "test-support/asgi_request.py")], {
      input: JSON.stringify([opts.method, path, body, join(dir, "test.db")]), encoding: "utf8",
    })
    assert.equal(result.status, 0, result.stderr)
    const response = JSON.parse(result.stdout)
    return reply(response.status, response.body)
  }
  let experimentId
  await mount(Intake, { onCreated: id => { experimentId = id } })
  await type(spec.protocol_text)
  await click("Submit protocol")
  assert.ok(experimentId)
  await mount(ExperimentReview, { id: experimentId })
  assert.match(document.body.textContent, /Requirements will appear here/)
  await click("Create plan")
  assert.equal(document.querySelector("blockquote").textContent, spec.requirements[0].source.quote)
  const link = "/plan?" + new URLSearchParams({ experiment: experimentId, version: plan.plan_version })
  assert.equal(document.querySelector(".primary").getAttribute("href"), link)
  await mount(ExperimentReview, { id: experimentId, key: "reopen" })
  assert.equal(document.querySelector(".primary").getAttribute("href"), link)
  assert.deepEqual(calls.filter(([method]) => method === "POST").map(([, path]) => path), [
    "/api/experiments", "/api/experiments/" + experimentId + "/plan",
  ])
})
