import { expect, test } from "@playwright/test"
import plan from "../../../contracts/v1/fixtures/WorkflowPlan.json"
import scenario from "../../../contracts/v1/fixtures/FaultScenario.json"

test("local failure stays visible through revision and re-test", async ({ page, baseURL }) => {
  const root = { ...plan, plan_version: "baseline" }
  const plans = [root]
  const requests: string[] = []
  await page.route("**/api/**", async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    requests.push(request.method() + " " + path)
    const prefix = "/api/experiments/" + plan.experiment_id
    if (path === "/api/experiments") return route.fulfill({ json:[{experiment_id:plan.experiment_id,title:"Fixture carrier",mode:"local_mock"}] })
    if (path === prefix + "/official-level") return route.fulfill({ json:{level:null} })
    if (path === "/api/levels") return route.fulfill({ json:{levels:[]} })
    if (["/api/platform/packages","/api/practices",prefix+"/evaluations",prefix+"/runs",prefix+"/agent-preparations"].includes(path)) return route.fulfill({json:[]})
    if (path === prefix + "/versions") return route.fulfill({ json: { versions: plans } })
    if (path === prefix + "/plan") {
      const body = request.postDataJSON()
      expect(body).toEqual({ parent_version: "baseline", reason: "Require an observation" })
      const revision = { ...root, ...body, plan_version: "revision", changed_action_ids: [scenario.action_id] }
      plans.push(revision)
      return route.fulfill({ status: 201, json: revision })
    }
    expect(path).toBe(prefix + "/stress-test")
    const { plan_version } = request.postDataJSON()
    const initial = plan_version === root.plan_version
    return route.fulfill({ json: { plan_version, source: "local_mock", scenarios: [
      { scenario, outcome: initial ? "failed" : "passed", evidence_ids: [initial ? "fixture-missing-guard" : "fixture-escalated"] },
      { scenario: { ...scenario, scenario_id: "uncertain-outcome", expected_response: "stop" },
        outcome: "blocked", evidence_ids: [] },
    ] } })
  })
  await page.goto(new URL("/chaos?experiment=" + plan.experiment_id, baseURL ?? "http://127.0.0.1:3000").href)
  await expect(page.getByText("Local mock", { exact: true })).toBeVisible()
  await page.getByRole("button", { name: "Test baseline baseline" }).click()
  await expect(page.getByText("Failed", { exact: true })).toBeVisible()
  await page.getByLabel("Reason for revision").fill("Require an observation")
  await page.getByRole("button", { name: "Create revision from baseline" }).click()
  await expect(page.getByRole("columnheader", { name: "Revision · revision" })).toBeVisible()
  await expect(page.getByText("No completed test").first()).toBeVisible()
  await page.getByRole("button", { name: "Test revision revision" }).click()
  const row = page.getByRole("row").filter({ hasText: scenario.scenario_id })
  await expect(row.getByText("Failed", { exact: true })).toBeVisible()
  await expect(row.getByText("Passed", { exact: true })).toBeVisible()
  await expect(row.getByText("fixture-missing-guard")).toBeVisible()
  await expect(row.getByText("fixture-escalated")).toBeVisible()
  await expect(page.getByText("Blocked", { exact: true })).toHaveCount(2)
  await expect(page.getByText("Stop safely", { exact: true })).toBeVisible()
  expect(requests.filter(path => path.startsWith("POST ")).map(path => path.split("/").pop()))
    .toEqual(["stress-test", "plan", "stress-test"])
})
