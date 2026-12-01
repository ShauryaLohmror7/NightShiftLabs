// Run from web with node --require tsx/cjs. The test-only DOM can be supplied via NODE_PATH.
import assert from "node:assert/strict"
import { afterEach, test } from "node:test"
import { createRequire } from "node:module"

const require = createRequire(import.meta.url)
const { JSDOM } = require("jsdom")
const dom = new JSDOM("<div id='root'></div>", { url: "http://localhost/operator?run=test" })
const { window } = dom
Object.assign(globalThis, { window, document: window.document, FormData: window.FormData,
  IS_REACT_ACT_ENVIRONMENT: true, requestAnimationFrame: callback => queueMicrotask(callback) })
require.extensions[".css"] = module => { module.exports = {} }
const { act, createElement } = require("react")
const { createRoot } = require("react-dom/client")
const { RunConsole } = require("../console.tsx")
const { examples } = require("../fixtures.ts")

let root
const container = document.getElementById("root")
const button = name => [...container.querySelectorAll("button")].find(node => node.textContent === name)
const snapshot = (form, status = "awaiting_operator", source = "local_mock") =>
  ({ run_id: "test", plan_version: "v1", source, status, pending_form: form })
const receipt = data => Response.json(data)
const oneBoolean = (name, prompt) => ({
  form_id: name, prompt, fields_schema: {
    type: "object", properties: { [name]: { type: "boolean" } }, required: [name],
  },
})

async function render(t, get, post) {
  t.mock.method(globalThis, "fetch", async (path, init) => {
    if (path === "/api/runs/test" && init.method === "GET") return get()
    assert.equal(path, "/api/runs/test/operator-responses")
    assert.equal(init.method, "POST")
    return post(JSON.parse(init.body), init.headers.get("Idempotency-Key"))
  })
  root = createRoot(container)
  await act(() => root.render(createElement(RunConsole, { runId: "test" })))
}

afterEach(async () => { if (root) await act(() => root.unmount()) })
const submit = () => act(() => container.querySelector("form").requestSubmit())
const fill = values => {
  for (const [name, value] of Object.entries(values)) container.querySelector(`[name="${name}"]`).value = value
}

test("Level 5 renders consecutive official forms including confirm, removal and cleaning", async t => {
  const lid = oneBoolean("lid_removed", "Take the lid off the plate on the bench.")
  const confirm = { form_id: "load", prompt: "Put the plate on the carrier, well A1 at the back left.",
    fields_schema: { type: "object", properties: { confirmed: { type: "boolean", default: true } } } }
  const unload = { form_id: "unload", prompt: "Remove the plate and check for spilled liquid.",
    fields_schema: { type: "object", properties: { plate_removed: { type: "boolean" }, spill: { type: "boolean" } },
      required: ["plate_removed", "spill"] } }
  const clean = oneBoolean("cleaned", "Clean the carrier with 70 % ethanol on a lint-free tissue and dry it.")
  const forms = [examples[0], lid, confirm, unload, clean]
  const calls = []
  await render(t, () => receipt(snapshot(forms[0])), (body, key) => {
    assert.ok(key)
    assert.equal(body.form_id, forms[calls.length].form_id)
    calls.push(body.answers)
    return receipt(forms[calls.length] ? snapshot(forms[calls.length]) : snapshot(null, "completed"))
  })
  for (const control of container.querySelectorAll("input, select")) {
    assert.equal(control.labels.length, 1)
    assert.equal(control.labels[0].control, control)
    assert.equal(control.tabIndex, 0)
  }
  assert.equal(container.querySelector("select[name=lid_removed]").value, "")
  assert.deepEqual([...container.querySelector("[name=read_mode]").options].map(option => option.value), ["", "full plate", "columns 1-6"])
  await submit()
  assert.equal(calls.length, 0)
  fill({ barcode: "0018", initials: "KM", read_mode: "columns 1-6", lid_removed: "false" })
  await submit()
  assert.match(container.textContent, /Take the lid off/)
  fill({ lid_removed: "true" })
  await submit()
  await submit()
  assert.equal(calls.length, 2)
  const checkbox = container.querySelector("[name=confirmed]")
  assert.equal(checkbox.checked, false)
  checkbox.checked = true
  await submit()
  fill({ plate_removed: "true", spill: "true" })
  await submit()
  assert.match(container.textContent, /70 % ethanol/)
  fill({ cleaned: "true" })
  await submit()
  assert.deepEqual(calls, [
    { barcode: "0018", initials: "KM", read_mode: "columns 1-6", lid_removed: false }, { lid_removed: true },
    { confirmed: true }, { plate_removed: true, spill: true }, { cleaned: true },
  ])
  assert.match(container.textContent, /Completed/)
})

test("hold preserves the draft and focus, repeated submits send only one weighing, stopped is reported by the backend", async t => {
  const posted = []
  const pending = Promise.withResolvers()
  await render(t, () => receipt(snapshot(examples[1])), (body, key) => { posted.push({ body, key }); return pending.promise })
  fill({ barcode: "001", sample_plate_g: "92.4", counterweight_g: "88.9" })
  await act(() => button("Hold response and escalate").click())
  assert.equal(document.activeElement, button("Return to prompt"))
  assert.match(container.textContent, /Responses on hold in this console/)
  await submit()
  assert.equal(posted.length, 0)
  await act(() => button("Return to prompt").click())
  assert.equal(document.activeElement, button("Hold response and escalate"))
  await act(() => {
    const form = container.querySelector("form")
    form.requestSubmit()
    form.requestSubmit()
  })
  assert.match(container.textContent, /Waiting for receipt/)
  assert.equal(posted.length, 1)
  assert.deepEqual(posted[0].body.answers, { barcode: "001", sample_plate_g: 92.4, counterweight_g: 88.9 })
  await act(() => pending.resolve(receipt(snapshot(null, "stopped"))))
  assert.match(container.textContent, /controller reports that this run stopped/)
  assert.equal(container.querySelector("form"), null)
})

test("uncertain receipt can replay only the same answers under the original key", async t => {
  const calls = []
  await render(t, () => receipt(snapshot(oneBoolean("completed", "Check the device."))), (body, key) => {
    calls.push({ body, key })
    if (calls.length === 1) throw new TypeError("Connection lost")
    return receipt(snapshot(null, "failed"))
  })
  await submit()
  assert.deepEqual(calls, [])
  fill({ completed: "false" })
  await submit()
  assert.match(container.textContent, /Receipt is uncertain/)
  assert.equal(container.querySelector("fieldset").disabled, true)
  await act(() => button("Refresh run").click())
  await act(() => button("Retry identical response").click())
  assert.equal(calls.length, 2)
  assert.deepEqual(calls[0], calls[1])
  assert.deepEqual(calls[0].body.answers, { completed: false })
})

test("server validation allows correction, stale form and unavailable snapshot block further submission", async t => {
  const calls = []
  let online = true
  await render(t, () => online ? receipt(snapshot(examples[1])) : Response.json({message:"Offline"}, {status:503}), (body, key) => {
    calls.push({ body, key })
    return Response.json({ message: calls.length === 1 ? "Check the weight." : "Prompt expired." }, { status: calls.length === 1 ? 422 : 409 })
  })
  fill({ barcode: "005", sample_plate_g: "90", counterweight_g: "91" })
  await submit()
  assert.match(container.textContent, /Check the weight/)
  fill({ counterweight_g: "90" })
  online = false
  await act(() => button("Refresh run").click())
  assert.match(container.textContent, /Last known state/)
  await submit()
  assert.equal(calls.length, 1)
  online = true
  await act(() => button("Refresh run").click())
  await submit()
  assert.notEqual(calls[0].key, calls[1].key)
  assert.match(container.textContent, /Prompt expired/)
  await submit()
  assert.equal(calls.length, 2)
})

for (const source of ["replay", "platform"]) {
  test(source + " shows the pending prompt read-only", async t => {
    let calls = 0
    await render(t, () => receipt(snapshot(examples[0], "awaiting_operator", source)), () => { calls++ })
    assert.equal(container.querySelector("fieldset").disabled, true)
    await submit()
    assert.equal(calls, 0)
  })
}

test("a delayed refresh from before an accepted response cannot restore the consumed prompt", async t => {
  let reads = 0
  const delayed = Promise.withResolvers()
  await render(t, () => ++reads === 1 ? receipt(snapshot(examples[1])) : delayed.promise,
    () => receipt(snapshot(null, "running")))
  await act(() => button("Refresh run").click())
  fill({ barcode: "008", sample_plate_g: "91", counterweight_g: "91" })
  await submit()
  assert.match(container.textContent, /Waiting for the next operator prompt/)
  await act(() => delayed.resolve(receipt(snapshot(examples[1]))))
  assert.equal(container.querySelector("form"), null)
})
