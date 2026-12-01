import assert from "node:assert/strict"
import test from "node:test"
import { renderToStaticMarkup } from "react-dom/server"
import type { Action, WorkflowPlan } from "../../../src/client/contracts.generated"
import { wire } from "../../../src/client/wire"
import { ActionDetails, Issues, RevisionDiff } from "../details"
import { bundledExample, checkVersion, loadReview, revise } from "../data"
import { connections, diffActions, graphModel, planUrl } from "../model"

const [base, corrected] = bundledExample.versions
const result = bundledExample.validation!

test("the canonical blocked carrier fixture and its guarded revision retain distinct evidence", () => {
  const snapshot = structuredClone(base)
  wire("WorkflowPlan")(corrected)
  assert.equal(corrected.parent_version, result.plan_version)
  assert.equal(base.actions[0].when, undefined)
  assert.deepEqual(graphModel(base).edges, [])
  assert.deepEqual(graphModel(corrected).edges, [{
    source: "check-occupancy", target: "close-carrier", label: "If check-occupancy.empty = true",
    conditional: true, loop: false,
  }])
  assert.deepEqual(diffActions(base, corrected).map(c => [c.id, c.kind, c.fields.map(f => f.key)]), [
    ["check-occupancy", "Added", []], ["close-carrier", "Changed", ["when"]],
  ])
  assert.deepEqual(base, snapshot)
  assert.deepEqual(corrected.evidence_ids, ["fixture-event-1"])
})

const action = (id: string, extra?: Partial<Action>): Action => ({
  action_id: id, operation: id, kind: "compute", requirement_ids: ["r"], ...extra,
})

test("out-of-order and parallel actions render only declared dependencies and both branch predicates", () => {
  const yes = action("yes", { depends_on: ["decision"], when: { action_id: "decision", field: "ok", equals: true } })
  const no = action("no", { when: { action_id: "decision", field: "ok", equals: false } })
  const last = action("finish", { window: { anchor_action_id: "yes", earliest_s: 4, latest_s: 9, anchor_edge: "end" } })
  const model = graphModel({ ...base, actions: [last, yes, no, action("decision"), action("other")] })
  assert.deepEqual(model.edges.map(e => e.label), ["4–9 s from end", "After · If decision.ok = true", "If decision.ok = false"])
  const positions = Object.fromEntries(model.nodes.map(n => [n.action.action_id, n.position]))
  assert.equal(positions.yes.y, positions.no.y)
  assert.notEqual(positions.yes.x, positions.no.x)
  assert.ok(positions.finish.y > positions.yes.y && positions.yes.y > positions.decision.y)
})

test("repeat exit criteria and caps remain on the repeated action for self and external predicates", () => {
  for (const source of ["poll", "prior"]) {
    const poll = action("poll", { repeat_until: { action_id: source, field: "value", equals: "stable" }, max_iterations: 3 })
    const model = graphModel({ ...base, actions: [poll, action("prior")] })
    assert.deepEqual(model.edges.filter(e => e.loop).map(e => [e.source, e.target, e.label]),
      [["poll", "poll", `Until ${source}.value = "stable" · max 3`]])
    assert.equal(model.edges.filter(e => !e.loop).length, source === "prior" ? 1 : 0)
    assert.match(renderToStaticMarkup(<ActionDetails action={poll} />), /at most 3 iteration/)
  }
  assert.match(connections(action("once", { repeat_until: { action_id: "once", field: "ok", equals: true } }))[0].label, /max 1$/)
})

test("cycles and missing references leave the action list available", () => {
  const one = action("a", { depends_on: ["b"] })
  assert.throws(() => graphModel({ ...base, actions: [one] }), /Missing action b/)
  assert.throws(() => graphModel({ ...base, actions: [one, action("b", { depends_on: ["a"] })] }), /cycle/)
  assert.equal(connections(one)[0].source, "b")
})

test("diff compares action content to its parent, normalizes defaults and ignores JSON key order", () => {
  const before = action("x", { parameters: { p: { b: 2, a: 1 } } })
  const parent = { ...base, actions: [before, action("deleted")] }
  const equal = action("x", { parameters: { p: { a: 1, b: 2 } }, depends_on: [], form: null, max_iterations: 1 })
  assert.deepEqual(diffActions(parent, { ...corrected, actions: [equal] }).map(c => [c.kind, c.id]), [["Removed", "deleted"]])
  assert.match(renderToStaticMarkup(<RevisionDiff plan={corrected} />), /unavailable/)
  const diff = renderToStaticMarkup(<RevisionDiff plan={corrected} parent={base} />)
  for (const text of ["Added", "Changed", "when before", "when after"]) assert.ok(diff.includes(text))
})

test("findings render source, severity, observed/expected and remediation with a native action control", () => {
  const rendered = renderToStaticMarkup(<Issues issues={result.issues} plan={base} inspect={() => {}} />)
  for (const text of ["unknown", "state.carrier.unknown", "confirmed empty carrier", "Unknown (null)", "fixture-event-1", "Ask the operator"]) {
    assert.ok(rendered.includes(text))
  }
  assert.match(rendered, /<button[^>]*>close-carrier<\/button>/)
})

test("fixture retrieval and experiment reads use the typed API and preserve provenance", async t => {
  const calls: string[] = []
  const payloads: Record<string, unknown> = {
    "/api/fixtures/WorkflowPlan": base, "/api/fixtures/ValidationResult": result,
    "/api/experiments/x%20y": { experiment_id: "x y", mode: "platform", protocol_text: "review", spec: null },
    "/api/experiments/x%20y/versions": { versions: [{ ...base, experiment_id: "x y" }] },
  }
  t.mock.method(globalThis, "fetch", async (path: string, init: RequestInit) => {
    calls.push(path)
    assert.equal(init.method, "GET")
    assert.ok(Object.hasOwn(payloads, path))
    return Response.json(payloads[path])
  })
  assert.deepEqual(await loadReview(null), bundledExample)
  assert.equal((await loadReview("x y")).source, "Platform simulation")
  assert.equal(calls.length, 4)
  assert.equal(planUrl("x y", "v/2", "a & b"), "/plan?experiment=x+y&version=v%2F2&action=a+%26+b")
  payloads["/api/experiments/x%20y/versions"] = { versions: [base] }
  await assert.rejects(loadReview("x y"), /different experiment/)
})

test("validation and revision are explicit versioned requests, with mismatches rejected", async t => {
  const calls: Array<[string, unknown]> = []
  let validation = result
  let child: WorkflowPlan = corrected
  t.mock.method(globalThis, "fetch", async (path: string, init: RequestInit) => {
    assert.equal(init.method, "POST")
    calls.push([path, JSON.parse(String(init.body))])
    return Response.json(path.endsWith("/validate") ? validation : child)
  })
  assert.deepEqual(await checkVersion(base), result)
  assert.deepEqual(await revise(base, "  check occupancy  "), child)
  assert.deepEqual(calls, [
    ["/api/experiments/fixture-carrier/validate", { plan_version: "v1" }],
    ["/api/experiments/fixture-carrier/plan", { parent_version: "v1", reason: "check occupancy" }],
  ])
  validation = { ...result, plan_version: "old" }
  await assert.rejects(checkVersion(base), /different plan version/)
  child = { ...corrected, parent_version: "other" }
  await assert.rejects(revise(base, "change"), /unrelated revision/)
})

test("service errors never switch a requested experiment into fixture mode", async t => {
  t.mock.method(globalThis, "fetch", async () => Response.json({
    code: "unavailable", message: "Planner service unavailable",
  }, { status: 503 }))
  await assert.rejects(loadReview("real"), { status: 503 })
  await assert.rejects(revise(base, "change"), { status: 503 })
})
