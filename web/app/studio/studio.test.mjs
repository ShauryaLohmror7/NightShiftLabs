import assert from "node:assert/strict"
import { test, beforeEach, afterEach } from "node:test"
import { join } from "node:path"
import { spawnSync } from "node:child_process"
import { mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs"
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
const { StudioRoute } = loadTsx("./studio-route.tsx", import.meta.url)
const { AppRouterContext } = loadTsx("next/dist/shared/lib/app-router-context.shared-runtime.js", import.meta.url)
const { SearchParamsContext } = loadTsx("next/dist/shared/lib/hooks-client-context.shared-runtime.js", import.meta.url)
const { Intake } = loadTsx("./intake.tsx", import.meta.url)
const { ExperimentReview } = loadTsx("./experiment-review.tsx", import.meta.url)
const experiment = { experiment_id: spec.experiment_id, protocol_text: spec.protocol_text, mode: "local_mock" }
const route = "/api/experiments/" + spec.experiment_id
const originalFetch = global.fetch
let root
let calls
let replies
let catalogResponse
let fixtureResponse
const fixtureCall = ["GET", "/api/fixtures/ExperimentSpec", undefined]

const catalogCall = ["GET", "/api/levels", undefined]
const challengeDir = new URL("../../../challenges/", import.meta.url)
const published = readdirSync(challengeDir).filter(name => /^level-[1-7]-.*\.md$/.test(name)).map(filename => {
  const protocol_text = readFileSync(new URL(filename, challengeDir), "utf8")
  const [, number, title] = protocol_text.match(/^# Level (\d+): ([^\r\n]+)/)
  return { level: Number(number), title, filename, protocol_text }
})
const catalog = { levels: [...published.map(({ level, title }) => ({ level, title })), { level: 8, title: "Unseen" }] }

async function selectLevel(level) {
  const select = document.querySelector("#protocol-source")
  await React.act(async () => {
    select.value = String(level)
    select.dispatchEvent(new dom.window.Event("change", { bubbles: true }))
  })
}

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
  catalogResponse = () => reply(200, catalog)
  fixtureResponse = () => reply(200, spec)
  global.fetch = async (path, options) => {
    const call = [options.method, path, options.body ? JSON.parse(options.body) : undefined]
    calls.push(call)
    if (path === catalogCall[1] && options.method === "GET") return catalogResponse()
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
    catalogCall, fixtureCall,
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
  assert.deepEqual(calls, [catalogCall, fixtureCall])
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
  assert.deepEqual(calls, [catalogCall, fixtureCall, post, post])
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
  assert.equal(document.querySelector('a[href="/studio?new=1"]').textContent, "New protocol")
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
  assert.deepEqual(calls, [catalogCall, fixtureCall, fixtureCall])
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

function useLocalApi(t) {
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
}

const localApi = {
  skip: process.env.STUDIO_PYTHON ? false : "Set STUDIO_PYTHON to the integrated Python environment for B02/B04.",
}

test("B02 HTTP routes persist the submitted protocol and plan through SQLite", localApi, async t => {
  useLocalApi(t)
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

test("the seven API imports match the published challenge files verbatim and leave the custom draft available", localApi, async t => {
  useLocalApi(t)
  let receipt
  await mount(Intake, { onCreated: (id, level) => { receipt = { id, level } } })
  await type("A custom draft")
  assert.equal(published.length, 7)
  assert.deepEqual([...document.querySelector("select").options].slice(1).map(option => option.textContent.trim()),
    published.map(({ level, title }) => "Level " + level + " · " + title))
  assert.ok(!calls.some(([, path]) => path.endsWith("/protocol")))
  for (const protocol of published) {
    await selectLevel(protocol.level)
    assert.equal(document.querySelector("textarea").value, protocol.protocol_text)
    assert.equal(document.querySelector(".studio-origin").textContent, "Published protocol · " + protocol.filename)
  }
  await selectLevel("")
  assert.equal(document.querySelector("textarea").value, "A custom draft")
  const chosen = published[0]
  await selectLevel(chosen.level)
  await click("Submit protocol")
  assert.ok(receipt?.id)
  assert.equal(receipt.level, chosen.level)
  assert.deepEqual(calls.at(-1), ["POST", "/api/experiments", { mode: "local_mock", protocol_text: chosen.protocol_text }])
})

test("catalog failure leaves custom entry usable and retry restores the picker", async () => {
  catalogResponse = () => reply(503, { code: "unavailable", message: "Challenge list unavailable." })
  await mount(Intake, { onCreated: assert.fail })
  await type("A hand-written protocol")
  assert.match(document.querySelector("[role=alert]").textContent, /Challenge list unavailable/)
  catalogResponse = () => reply(200, catalog)
  await click("Retry catalog")
  assert.equal(document.querySelector("#protocol-source").disabled, false)
  assert.equal(document.querySelector("textarea").value, "A hand-written protocol")
})

test("a failed protocol switch preserves the draft and can retry the same import", async () => {
  const [first, second] = published
  const loading = deferred()
  replies.push(reply(200, first), loading.promise, reply(200, second))
  await mount(Intake, { onCreated: assert.fail })
  await selectLevel(first.level)
  await type("Keep this edit")
  await selectLevel(second.level)
  assert.match(document.body.textContent, new RegExp("Loading " + second.title))
  assert.ok(button("Submit protocol").matches(":disabled"))
  await React.act(async () => loading.resolve(reply(503, { code: "unavailable", message: "Document unavailable." })))
  assert.equal(document.querySelector("textarea").value, "Keep this edit")
  assert.match(document.querySelector(".studio-origin").textContent, /Edited copy/)
  assert.equal(document.querySelector("select").value, String(first.level))
  await click("Retry protocol import")
  assert.equal(document.querySelector("textarea").value, second.protocol_text)
  assert.equal(document.querySelector("select").value, String(second.level))
})

for (const source of ["published protocol", "edited copy", "custom upload"]) {
  test("submission through the new protocol route uses " + source + " and opens the correct experiment URL", async () => {
    const protocol = published[0]
    const official = source === "published protocol"
    const text = official ? protocol.protocol_text : "  Custom instructions with trailing whitespace.\n"
    const navigations = []
    replies.push(reply(200, protocol), reply(201, { ...experiment, protocol_text: text }),reply(200,{versions:[]}),reply(201,plan))
    await mount(AppRouterContext.Provider, {
      value: { push: url => navigations.push(url) },
      children: React.createElement(SearchParamsContext.Provider, {
        value: new URLSearchParams({ new: "1", experiment: "previous" }),
      }, React.createElement(StudioRoute)),
    })
    await selectLevel(protocol.level)
    if (source === "custom upload") {
      await upload(new File([text], "custom.txt"))
      assert.equal(document.querySelector("select").value, "")
      assert.equal(document.querySelector(".studio-origin"), null)
    } else if (!official) {
      await type(text)
      assert.match(document.querySelector(".studio-origin").textContent, /Edited copy/)
    }
    await click("Submit protocol")
    assert.deepEqual(calls.slice(-3), [["POST", "/api/experiments", { protocol_text: text, mode: "local_mock" }],["GET",route+"/versions",undefined],["POST",route+"/plan",{}]])
    const search = new URLSearchParams({ experiment: experiment.experiment_id })
    if (official) search.set("level", String(protocol.level))
    search.set("version",plan.plan_version)
    assert.deepEqual(navigations, ["/studio?" + search])
  })
}

test("a saved edited copy reopens with its source and can return to the original custom draft offline", async () => {
  const { DRAFT_KEY } = loadTsx("../../src/client/drafts.ts", import.meta.url)
  sessionStorage.setItem(DRAFT_KEY, "Legacy custom draft")
  const protocol = published[0]
  replies.push(reply(200, protocol))
  await mount(Intake, { onCreated: assert.fail })
  assert.equal(document.querySelector("textarea").value, "Legacy custom draft")
  await selectLevel(protocol.level)
  await type("Edited draft")
  await click("Save draft in tab")
  catalogResponse = () => reply(503, { code: "unavailable", message: "Challenge list unavailable." })
  await mount(Intake, { key: "reopen", onCreated: assert.fail })
  assert.match(document.querySelector(".studio-origin").textContent, /Edited copy/)
  assert.equal(document.querySelector("textarea").value, "Edited draft")
  assert.equal(document.querySelector("select").value, String(protocol.level))
  await selectLevel("")
  assert.equal(document.querySelector("textarea").value, "Legacy custom draft")
})
