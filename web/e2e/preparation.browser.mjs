// Exercise a local A02 preparation through Studio and Planner on the running development stack.
import assert from "node:assert/strict"
import {readFile} from "node:fs/promises"
import {chromium} from "@playwright/test"

const base = new URL(process.env.NIGHTSHIFT_BROWSER_URL ?? "http://127.0.0.1:3100")
assert.ok(["localhost","127.0.0.1"].includes(base.hostname))
const browser = await chromium.launch()
try {
  const page=await browser.newPage({reducedMotion:"reduce"})
  page.setDefaultTimeout(30000)
  await page.goto(new URL("/studio?new=1",base).href)
  const text=await readFile(new URL("../../tests/a02/practice/reader-mean.txt",import.meta.url),"utf8")
  await page.getByLabel("Protocol text",{exact:true}).fill(text)
  await page.getByRole("button",{name:"Submit protocol"}).click()
  await page.getByRole("button",{name:"Create plan"}).click()
  await page.getByRole("link",{name:"Review plan"}).click()
  const panel=page.getByRole("region",{name:"Agent preparation"})
  await panel.getByRole("button",{name:"Rehearse with agent"}).click()
  const result=panel.locator("summary").filter({hasText:"Local scientific result · passed"})
  await result.waitFor({timeout:115000})
  await result.click()
  const report=JSON.parse(await panel.locator("details[open] pre").innerText())
  assert.equal(report.mean,0.00485)
  assert.equal(report.readings.A2,0.0002)
  assert.equal(report.readings.H11,0.0095)
  assert.ok(await panel.getByRole("list",{name:"Observed agent stages"}).getByRole("listitem").count()>3)
  await page.reload()
  await result.waitFor()
  console.log("Verified persisted A02 agent checkpoints and local scientific result:",page.url(),JSON.stringify(report))
} finally { await browser.close() }
