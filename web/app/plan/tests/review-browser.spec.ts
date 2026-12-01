import { expect, test } from "@playwright/test"
import base from "../../../../contracts/v1/fixtures/WorkflowPlan.json"
import finding from "../../../../contracts/v1/fixtures/ValidationResult.json"

const pageUrl = "http://127.0.0.1:3000/plan"

test("fixture review follows version links and the action list with the keyboard", async ({ page }) => {
  await page.route("**/api/fixtures/*", route => route.fulfill({
    json: route.request().url().endsWith("/WorkflowPlan") ? base : finding,
  }))
  await page.goto(pageUrl)
  await expect(page.getByText("Verdict · blocked")).toBeVisible()
  const graph = page.getByRole("region", { name: "Workflow graph" })
  await expect(graph.locator(".plan-node[data-issue=true]")).toContainText("close-carrier")
  const next = page.getByRole("navigation", { name: "Version timeline" }).getByRole("link", { name: /v2/ })
  await next.focus()
  await page.keyboard.press("Enter")
  await expect(graph.locator(".plan-node")).toHaveCount(2)
  await expect(graph.getByText("If check-occupancy.empty = true")).toBeVisible()
  await expect(page.getByText("No validation result for this version.")).toBeVisible()
  await graph.getByRole("button", { name: /close-carrier/ }).click()
  await expect(page.getByRole("region", { name: "Selected action" })).toContainText("check-occupancy.empty = true")
  const toggle = page.getByRole("button", { name: "Action list" })
  await toggle.focus()
  await page.keyboard.press("Space")
  const action = page.getByRole("list", { name: "Action list" }).getByRole("button", { name: "close-carrier" })
  await page.getByRole("list", { name: "Action list" }).getByRole("button", { name: "check-occupancy" }).click()
  await action.focus()
  await page.keyboard.press("Enter")
  await expect(page.getByRole("region", { name: "Selected action" })).toContainText("check-occupancy.empty = true")
  await expect(page.getByRole("region", { name: "Revision diff" })).toContainText("when after")
  await expect(page).toHaveURL(/action=close-carrier/)
})

test("experiment validation is explicit and revision errors preserve the selected plan", async ({ page }) => {
  const calls: string[] = []
  await page.route("**/api/experiments/**", async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    calls.push(req.method() + " " + path)
    if (path.endsWith("/validate")) {
      expect(req.postDataJSON()).toEqual({ plan_version: "v1" })
      return route.fulfill({ json: finding })
    }
    if (path.endsWith("/plan")) {
      expect(req.postDataJSON()).toEqual({ parent_version: "v1", reason: "Confirm the empty carrier" })
      return route.fulfill({ status: 409, json: { code: "stale", message: "Parent is stale" } })
    }
    if (path.endsWith("/versions")) return route.fulfill({ json: { versions: [base] } })
    return route.fulfill({ json: { experiment_id: base.experiment_id, mode: "local_mock", protocol_text: "review", spec: null } })
  })
  await page.goto(pageUrl + "?experiment=fixture-carrier&version=v1")
  await expect(page.getByText("No validation result for this version.")).toBeVisible()
  expect(calls.every(call => call.startsWith("GET "))).toBe(true)
  await page.getByRole("button", { name: "Validate version" }).click()
  await expect(page.getByText("Verdict · blocked")).toBeVisible()
  await page.getByLabel("Reason for a new revision").fill("Confirm the empty carrier")
  await page.getByRole("button", { name: "Request revision" }).click()
  await expect(page.getByRole("alert")).toContainText("Parent is stale")
  await expect(page.getByRole("navigation", { name: "Version timeline" }).getByRole("link")).toHaveCount(1)
})
