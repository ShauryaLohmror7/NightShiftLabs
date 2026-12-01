import { expect, test } from "@playwright/test"
import spec from "../../contracts/v1/fixtures/ExperimentSpec.json"
import event from "../../contracts/v1/fixtures/ExecutionEvent.json"

test("direct Studio links paint a dark viewport for both intake and recorded protocols", async ({page}) => {
  await page.emulateMedia({colorScheme:"light"})
  for (const path of ["/studio?level=3&capture=284c8156-23b4-4280-adc2-397b3638ee56","/studio?new=1"]) {
    await page.goto(path)
    await expect(page.getByRole("heading",{level:1})).toBeVisible()
    await expect(page.locator("html")).toHaveCSS("color-scheme","dark")
    await expect(page.locator("html")).toHaveCSS("background-color","rgb(21, 44, 49)")
    await expect(page.locator("body")).toHaveCSS("background-color","rgb(21, 44, 49)")
    await expect(page.getByLabel("Active experiment",{exact:true})).toHaveCSS("color-scheme","dark")
  }
})

test("open Studio, import a protocol and restore its tab draft", async ({ page }) => {
  await page.goto("/")
  await page.locator('main a[href="/studio"]').first().click()
  const editor = page.getByLabel("Protocol text")
  await page.getByLabel("Import protocol").setInputFiles({
    name: "carrier.txt", mimeType: "text/plain", buffer: Buffer.from(spec.protocol_text),
  })
  await expect(editor).toHaveValue(spec.protocol_text)
  await page.getByRole("button", { name: /save draft/i }).click()
  await expect(page.getByText("Draft saved in this tab.")).toBeVisible()
  await page.reload()
  await expect(editor).toHaveValue(spec.protocol_text)
})

test("recover the fixture catalog and replay the recorded source", async ({ page }, testInfo) => {
  await page.route("**/api/fixtures", route => route.fulfill({ status: 503, body: "{}" }), { times: 1 })
  await page.goto("/demo")
  await expect(page.getByRole("main").getByRole("alert")).toContainText("unavailable")
  await page.getByRole("button", { name: "Retry" }).click()
  await page.getByLabel("Model", { exact: true }).selectOption("ExperimentSpec")
  await expect(page.locator("pre").last()).toContainText(spec.protocol_text)

  const upload = page.getByLabel("Event file")
  await upload.setInputFiles({ name: "broken.jsonl", mimeType: "text/plain", buffer: Buffer.from("[{}]") })
  await expect(page.getByRole("main").getByRole("alert")).toContainText("does not match")
  await upload.setInputFiles({ name: "fixture.jsonl", mimeType: "text/plain", buffer: Buffer.from(JSON.stringify(event)) })
  const frame = page.getByRole("article", { name: "Recorded event" })
  await expect(frame).toContainText("Recorded source local_mock")
  await expect(frame).toContainText(event.kind)
  await expect(frame.getByRole("button", { name: "Next event" })).toBeDisabled()
  await frame.screenshot({ path: testInfo.outputPath("local-mock-replay.png") })
})
