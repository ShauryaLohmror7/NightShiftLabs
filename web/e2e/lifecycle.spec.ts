import { readFile } from "node:fs/promises"
import { expect, test, type Page } from "@playwright/test"
import spec from "../../contracts/v1/fixtures/ExperimentSpec.json"
import scenario from "../../contracts/v1/fixtures/FaultScenario.json"
import type { ExecutionEvent } from "../src/client/contracts.generated"

async function nextEvent(page: Page, path: string, after: number): Promise<ExecutionEvent> {
  return page.evaluate(({ path, after }) => new Promise<ExecutionEvent>((resolve, reject) => {
    const stream = new EventSource(path + "?after=" + after)
    const timer = setTimeout(fail, 6000)
    function fail() { stream.close(); clearTimeout(timer); reject(new Error("No replay frame at the requested cursor")) }
    stream.onerror = fail
    stream.onmessage = message => {
      clearTimeout(timer)
      stream.close()
      const frame = JSON.parse(message.data)
      if (message.lastEventId !== String(frame.sequence)) reject(new Error("SSE id differs from event sequence"))
      else resolve(frame)
    }
  }), { path, after })
}

test("Studio submission through local mock revision, operator stop and recorded replay", async ({ page }, testInfo) => {
  await page.goto("/studio")
  await page.getByLabel("Import protocol").setInputFiles({
    name: "carrier.txt", mimeType: "text/plain", buffer: Buffer.from(spec.protocol_text),
  })
  await expect(page.getByLabel("Protocol text")).toHaveValue(spec.protocol_text)
  await page.getByRole("button", { name: "Submit protocol" }).click()
  await page.getByRole("button", { name: "Create plan" }).click()
  const review = page.getByRole("link", { name: "Review plan" })
  await expect(review).toBeVisible()
  const link = new URL((await review.getAttribute("href"))!, page.url())
  const id = link.searchParams.get("experiment")
  const version = link.searchParams.get("version")
  expect(id).toBeTruthy()
  expect(version).toBeTruthy()
  const experiment = "/api/experiments/" + encodeURIComponent(id!)
  const api = page.request
  async function post(path: string, data: object, status: number, key?: string) {
    const result = await api.post(path, { data, headers: key ? { "Idempotency-Key": key } : {} })
    expect(result.status()).toBe(status)
    return result.json()
  }
  await review.click()
  await page.getByRole("button", { name: "Validate version" }).click()
  await expect(page.getByText("Verdict · blocked")).toBeVisible()

  await page.goto("/chaos?" + link.searchParams)
  await page.getByRole("button", { name: "Test baseline " + version }).click()
  const row = page.getByRole("row").filter({ hasText: scenario.scenario_id })
  await expect(row.getByText("Blocked", { exact: true })).toBeVisible()
  await page.getByLabel("Reason for revision").fill("Confirm occupancy before moving the carrier.")
  await page.getByRole("button", { name: "Create revision from " + version }).click()
  const retest = page.getByRole("button", { name: /^Test revision / })
  await retest.click()
  await expect(row.getByText("Blocked", { exact: true })).toBeVisible()
  await expect(row.getByText("Passed", { exact: true })).toBeVisible()
  await page.getByRole("main").screenshot({ path: testInfo.outputPath("local-mock-chaos.png") })
  const candidate = { plan_version: await page.getByLabel("Plan version").inputValue() }
  expect(candidate.plan_version).not.toBe(version)
  expect((await post(experiment + "/validate", candidate, 200)).status).toBe("passed")

  const receipt = await post(experiment + "/execute", candidate, 202, "start")
  expect(receipt).toMatchObject({ status: "awaiting_operator", source: "local_mock", ...candidate })
  const run = "/api/runs/" + encodeURIComponent(receipt.run_id)
  const snapshot = await (await api.get(run)).json()
  const first = await nextEvent(page, run + "/events", 0)
  expect(first).toMatchObject({ sequence: 1, source: "local_mock", kind: "operator.requested", run_id: receipt.run_id })
  const answer = { form_id: snapshot.pending_form.form_id, answers: { empty: false } }
  await post(run + "/operator-responses", { ...answer, answers: {} }, 422, "invalid")
  const runQuery = new URLSearchParams({ experiment: id!, run: receipt.run_id, version: candidate.plan_version })
  await page.goto("/operator?" + runQuery)
  const prompt = page.getByRole("article", { name: snapshot.pending_form.prompt })
  await prompt.getByRole("combobox", { name: "empty" }).selectOption({ label: "No" })
  await prompt.getByRole("button", { name: "Confirm and submit" }).press("Enter")
  await expect(page.getByText(/The controller reports that this run stopped/)).toBeVisible()
  const second = await nextEvent(page, run + "/events", first.sequence)
  expect(second).toMatchObject({ sequence: 2, kind: "operator.answered", payload: answer.answers })
  const report = await (await api.get(run + "/report")).json()
  expect(report).toMatchObject({ run_id: receipt.run_id, source: "local_mock", verification: "unverified",
    run_status: "stopped", result: {}, evidence_by_requirement: { [spec.requirements[0].requirement_id]: [first.event_id, second.event_id] } })

  await page.goto("/reports?" + runQuery)
  await expect(page.locator("dd[data-verdict]")).toHaveText("Unverified")
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download report JSON" }).click(),
  ])
  expect(JSON.parse(await readFile((await download.path())!, "utf8"))).toEqual(report)

  await page.goto("/demo")
  await page.getByLabel("Event file").setInputFiles({ name: "local-mock.jsonl", mimeType: "text/plain",
    buffer: Buffer.from([first, second].map(frame => JSON.stringify(frame)).join("\n")) })
  const frame = page.getByRole("article", { name: "Recorded event" })
  await expect(frame).toContainText(first.event_id)
  await frame.getByRole("button", { name: "Next event" }).click()
  await expect(frame).toContainText(second.event_id)
  await expect(frame).toContainText("Recorded source local_mock")
})
