import assert from "node:assert/strict"
import test from "node:test"
import { api } from "../../src/client/api"
import { checkReport, checkVersions, compareReports, planHref, type StressReport } from "./scenarios"
import type { FaultScenario } from "../../src/client/contracts.generated"
import fixture from "../../../contracts/v1/fixtures/FaultScenario.json"
import plan from "../../../contracts/v1/fixtures/WorkflowPlan.json"

const scenario = fixture as FaultScenario
const baseline: StressReport = {
  source: "local_mock", plan_version: "base",
  scenarios: [{ scenario, outcome: "failed", evidence_ids: ["fixture-baseline-observation"] }],
}
const revised: StressReport = {
  source: "local_mock", plan_version: "child",
  scenarios: [
    { scenario, outcome: "passed", evidence_ids: ["fixture-escalation"] },
    { scenario: { ...scenario, scenario_id: "missing-checkpoint", expected_response: "stop" },
      outcome: "blocked", evidence_ids: [] },
  ],
}

test("baseline, revision and local re-test use the frozen API and retain both sets of evidence", async t => {
  const calls: string[] = []
  const child = { ...plan, plan_version: "child", parent_version: "base", reason: "Require an observation" }
  const route = "/api/experiments/" + plan.experiment_id
  t.mock.method(globalThis, "fetch", async (path: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body))
    calls.push(path)
    assert.equal(init.method, "POST")
    if (path === route + "/plan") {
      assert.deepEqual(body, { parent_version: "base", reason: child.reason })
      return Response.json(child, { status: 201 })
    }
    assert.equal(path, route + "/stress-test")
    assert.ok(["base", "child"].includes(body.plan_version))
    return Response.json(body.plan_version === "base" ? baseline : revised)
  })
  const before = checkReport(await api.stressTest(plan.experiment_id, "base"), "base")
  const revision = await api.plan(plan.experiment_id, { parent_version: "base", reason: child.reason })
  assert.equal(checkVersions([revision], plan.experiment_id)[0].parent_version, before.plan_version)
  const after = checkReport(await api.stressTest(plan.experiment_id, revision.plan_version), "child")
  const [, recovery] = compareReports(before, after)[0]
  assert.equal(recovery.baseline?.outcome, "failed")
  assert.equal(recovery.revised?.outcome, "passed")
  assert.deepEqual(recovery.baseline?.evidence_ids, baseline.scenarios[0].evidence_ids)
  assert.deepEqual(recovery.revised?.evidence_ids, revised.scenarios[0].evidence_ids)
  const [, stop] = compareReports(before, after)[1]
  assert.equal(stop.baseline, undefined)
  assert.equal(stop.revised?.outcome, "blocked")
  assert.deepEqual(calls, [route + "/stress-test", route + "/plan", route + "/stress-test"])
})

test("a reused ID with changed response or injection site stays a separate row", () => {
  for (const change of [{ expected_response: "stop" } as const, { action_id: "different-action" }]) {
    const after = { ...revised, scenarios: [{ ...revised.scenarios[0], scenario: { ...scenario, ...change } }] }
    const rows = compareReports(baseline, after)
    assert.equal(rows.length, 2)
    assert.equal(rows[0][1].revised, undefined)
    assert.equal(rows[1][1].baseline, undefined)
  }
  assert.deepEqual(compareReports(), [])
})

test("wrong version, duplicate test records and platform-sourced reports cannot populate the matrix", async t => {
  assert.throws(() => checkReport(baseline, "child"), /different plan version/)
  assert.throws(() => checkReport({ ...baseline, scenarios: [...baseline.scenarios, ...baseline.scenarios] }, "base"), /duplicate/)
  t.mock.method(globalThis, "fetch", async () => Response.json({ ...baseline, source: "platform" }))
  await assert.rejects(api.stressTest(plan.experiment_id, "base"))
})

test("affected action links round-trip opaque version, action and experiment IDs", () => {
  const url = new URL(planHref("e /#", "v&2", "action?"), "http://localhost")
  assert.equal(url.pathname, "/plan")
  assert.deepEqual(Object.fromEntries(url.searchParams), { experiment: "e /#", version: "v&2", action: "action?" })
})
