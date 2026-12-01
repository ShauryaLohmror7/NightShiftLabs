import assert from "node:assert/strict"
import { createRequire } from "node:module"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import type { StressReport } from "./scenarios"
import type { FaultScenario } from "../../src/client/contracts.generated"
import example from "../../../contracts/v1/fixtures/FaultScenario.json"

// Next processes CSS modules at build time. The markup test only needs their class names.
const loader = createRequire(import.meta.url)
loader.extensions[".css"] = module => { module.exports = {} }
const { Matrix } = loader("./matrix.tsx") as typeof import("./matrix")
const scenario = example as FaultScenario

test("rendered comparison keeps the failure, untested revision and eventual evidence distinct", () => {
  const reports = new Map<string, StressReport>()
  const render = (revised?: string) => renderToStaticMarkup(createElement(Matrix, {
    experiment: "fixture-carrier", baseline: "initial", revised, reports,
  }))
  assert.match(render(), /Run a local stress test/)
  reports.set("initial", { plan_version: "initial", source: "local_mock", scenarios: [
    { scenario, outcome: "failed", evidence_ids: ["fixture-unhandled-error"] },
  ] })
  const before = render("revision")
  assert.match(before, /Failed/)
  assert.match(before, /No completed test/)
  assert.doesNotMatch(before, />Passed</)

  reports.set("revision", { plan_version: "revision", source: "local_mock", scenarios: [
    { scenario, outcome: "passed", evidence_ids: ["fixture-operator-escalation"] },
    { scenario: { ...scenario, expected_response: "stop", scenario_id: "missing-state" },
      outcome: "blocked", evidence_ids: [] },
  ] })
  const after = render("revision")
  for (const text of ["Local mock outcomes", "Escalate to an operator", "Failed", "fixture-unhandled-error",
    "Passed", "fixture-operator-escalation", "Blocked", "Stop safely", "Absent from report", "None supplied"]) {
    assert.ok(after.includes(text), text)
  }
  assert.match(after, /version=initial&amp;action=close-carrier/)
  assert.match(after, /version=revision&amp;action=close-carrier/)
})

test("empty local report has no verdict", () => {
  const report: StressReport = { plan_version: "baseline", source: "local_mock", scenarios: [] }
  const html = renderToStaticMarkup(createElement(Matrix, {
    experiment: "fixture", baseline: "baseline", reports: new Map([["baseline", report]]),
  }))
  assert.match(html, /no scenarios/)
  assert.doesNotMatch(html, />Passed</)
})
