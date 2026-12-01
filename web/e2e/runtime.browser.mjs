// Run against the normal local FastAPI + Next preview. Creates one local_mock experiment.
import assert from "node:assert/strict"
import { chromium } from "@playwright/test"

const base = new URL(process.env.NIGHTSHIFT_BROWSER_URL ?? "http://127.0.0.1:3100")
assert.ok(["localhost","127.0.0.1"].includes(base.hostname))
const browser = await chromium.launch()
const page = await browser.newPage({reducedMotion:"reduce"})
page.setDefaultTimeout(15000)
try {
  await page.goto(new URL("/studio?new=1",base).href)
  await page.getByLabel("Protocol text",{exact:true}).fill(
    "Collect rack_label (text). Ask the operator to move plate fixture-plate from IN_1 to READER. Read B3, F7 at 492 nm. Calculate the mean absorbance. RESULT keys: rack_label, readings, mean.")
  await page.getByRole("button",{name:"Submit protocol"}).click()
  await page.getByRole("button",{name:"Create plan"}).click()
  await page.getByRole("link",{name:"Review plan"}).click()
  await page.getByRole("button",{name:"Validate version"}).click()
  await page.getByText("Verdict · passed",{exact:true}).waitFor()
  const nav = page.getByRole("navigation",{name:"Experiment workflow"})
  await nav.getByRole("link",{name:"Mission Control",exact:true}).click()
  await page.getByRole("button",{name:"Start local run"}).click()
  await page.waitForURL(u=>u.pathname==="/lab" && u.searchParams.has("run"))
  await page.getByRole("button",{name:"Workspace tools"}).click()
  await page.getByRole("dialog",{name:"Workspace tools"}).getByRole("link",{name:"Operator Console"}).click()
  const fields = page.locator("main form")
  await fields.locator('input[name="rack_label"]').fill("browser-reference-plate")
  await fields.locator('button[type="submit"]').click()
  await page.getByRole("heading",{name:"Move plate fixture-plate from IN_1 to READER, then confirm."}).waitFor()
  const receipt = page.waitForResponse(r=>r.request().method()==="POST" && r.url().endsWith("/operator-responses"))
  await fields.locator('button[type="submit"]').click()
  const accepted=await receipt
  assert.equal(accepted.status(),200)
  assert.equal((await accepted.json()).status,"completed")
  await page.getByRole("button",{name:"Workspace tools"}).click()
  await page.getByRole("dialog",{name:"Workspace tools"}).getByRole("link",{name:"Results",exact:true}).click()
  await page.getByRole("heading",{name:"Plate heatmap"}).waitFor()
  await page.getByRole("button",{name:/^F7 · /}).click()
  assert.match(await page.locator(".plate-reading").innerText(),/0\.0067/)
  console.log("Normal UI completed local intake, plan, validation, execution, two operator responses and report:",page.url())
} finally { await browser.close() }
