import type { api } from "../../src/client/api"
import type { FaultScenario, WorkflowPlan } from "../../src/client/contracts.generated"

export type StressReport = Awaited<ReturnType<typeof api.stressTest>>
export type ScenarioResult = StressReport["scenarios"][number]

function identity(scenario: FaultScenario) {
  // A reused ID with different injection conditions is a different test.
  return JSON.stringify([scenario.scenario_id, scenario.action_id, scenario.error,
    scenario.expected_response, scenario.source_ref, scenario.source])
}

export function checkReport(report: StressReport, version: string) {
  if (report.plan_version !== version) throw new Error("The service returned a test for a different plan version.")
  const keys = report.scenarios.map(result => identity(result.scenario))
  if (new Set(keys).size !== keys.length) throw new Error("The test response contains duplicate scenarios.")
  return report
}

export function checkVersions(plans: WorkflowPlan[], experiment: string) {
  if (plans.some(plan => plan.experiment_id !== experiment) ||
      new Set(plans.map(plan => plan.plan_version)).size !== plans.length) {
    throw new Error("The service returned an inconsistent plan history.")
  }
  return plans
}

export function compareReports(baseline?: StressReport, revised?: StressReport) {
  const rows = new Map<string, {
    scenario: FaultScenario
    baseline?: ScenarioResult
    revised?: ScenarioResult
  }>()
  for (const [phase, report] of [["baseline", baseline], ["revised", revised]] as const) {
    for (const result of report?.scenarios ?? []) {
      const key = identity(result.scenario)
      const row = rows.get(key) ?? { scenario: result.scenario }
      rows.set(key, { ...row, [phase]: result })
    }
  }
  return [...rows.entries()]
}

export function planHref(experiment: string, version: string, action?: string) {
  const query = new URLSearchParams({ experiment, version })
  if (action) query.set("action", action)
  return "/plan?" + query
}
