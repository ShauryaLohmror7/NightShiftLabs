import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { test } from "node:test"
import { fileURLToPath } from "node:url"
import { renderToStaticMarkup } from "react-dom/server"
import { loadReport } from "../report-source"
import { ReportView } from "../report"

test("displays the A14 wash output returned by B02's stored report endpoint", async t => {
  const script = fileURLToPath(new URL("./wash_response.py", import.meta.url))
  const body = execFileSync(process.env.PYTHON ?? "python3", [script], { encoding: "utf8" })
  t.mock.method(globalThis, "fetch", async (path: string) => {
    assert.equal(path, "/api/runs/local-wash/report")
    return new Response(body, { headers: { "content-type": "application/json" } })
  })
  const report = await loadReport("local-wash")
  const html = renderToStaticMarkup(<ReportView report={report} fixture={false}/>)
  assert.match(html, /96 measured wells/)
  assert.match(html, /Mean OD<\/dt><dd>0.006</)
  assert.match(html, /Assay result<\/dt><dd>Failed</)
  assert.match(html, /0.101<small>Above limit/)
  assert.match(html, /Unverified/)
})
