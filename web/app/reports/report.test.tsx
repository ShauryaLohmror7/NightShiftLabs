import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { renderToStaticMarkup } from "react-dom/server"
import type { ExperimentResult } from "../../src/client/contracts.generated"
import { wire } from "../../src/client/wire"
import { ApiError } from "../../src/client/transport"
import { elapsedMinutes, fittedLine, readsFor } from "./measurements"
import { Measurements } from "./measurements-view"
import { ReportView } from "./report"
import { loadReport, reportError } from "./report-source"
import { TraceView } from "./trace"

const fixture = (name: string) => JSON.parse(readFileSync(new URL("../../../contracts/v1/fixtures/" + name + ".json", import.meta.url), "utf8"))
const base = wire("ExperimentResult")(fixture("ExperimentResult"))

test("run lookup decodes only the requested report, rejects mismatches and never substitutes fixture data", async t => {
  const requests: string[] = []
  const report: ExperimentResult = { ...base, run_id: "run/2", result: { readings: { A1: 0.001234 }, passed: false } }
  const route = t.mock.method(globalThis, "fetch", async (path: string) => {
    requests.push(path)
    return Response.json(report)
  })
  const loaded = await loadReport("run/2")
  assert.equal(loaded.result.passed, false)
  assert.match(renderToStaticMarkup(<ReportView report={loaded} fixture={false}/>), />0\.001234</)
  await assert.rejects(loadReport("another"), /different run/)
  route.mock.mockImplementation(async (path: string) => {
    requests.push(path)
    return Response.json({ code: "pending", message: "Awaiting verification" }, { status: 409 })
  })
  await assert.rejects(loadReport("run/2"), (err: unknown) => reportError(err, "run/2").heading === "Report pending")
  assert.deepEqual(requests, ["/api/runs/run%2F2/report", "/api/runs/another/report", "/api/runs/run%2F2/report"])
  assert.equal(reportError(new ApiError(404, "Unknown run"), "absent").heading, "Run not found")
})

test("empty route uses the canonical fixture endpoint and labels its synthetic source", async t => {
  t.mock.method(globalThis, "fetch", async (path: string) => {
    assert.equal(path, "/api/fixtures/ExperimentResult")
    return Response.json(base)
  })
  const html = renderToStaticMarkup(<ReportView report={await loadReport()} fixture/>)
  for (const s of ["Contract fixture", "Local mock", "Stopped", "Unverified", "No plate measurements", "Download report JSON"]) assert.ok(html.includes(s), s)
  assert.doesNotMatch(html, /data-tone=/)
})

test("execution, verification and assay flags remain independent for all verdicts", () => {
  for (const verification of ["passed", "failed", "unverified"] as const) {
    const report: ExperimentResult = { ...base, run_status: "completed", verification, result: { passed: false, above_threshold: ["H12"] } }
    const html = renderToStaticMarkup(<ReportView report={report} fixture={false}/>)
    assert.match(html, /Execution<\/dt><dd>Completed/)
    assert.ok(html.includes('data-verdict="' + verification + '"'))
    assert.match(html, /Assay result<\/dt><dd>Failed/)
    assert.match(html, /Wells above threshold<\/dt><dd>H12/)
  }
})

test("sparse heatmap table preserves zero, outliers, missing and invalid observations", () => {
  const result = { readings: { A1: 0, A2: null, A3: false, H12: 0.123456789 }, above_threshold: ["H12"] }
  const html = renderToStaticMarkup(<Measurements result={result}/>)
  assert.match(html, /scope="col">12</)
  assert.match(html, /scope="row">H</)
  assert.match(html, /data-tone="0">0</)
  assert.match(html, /data-tone="4">0.123456789<small>Above limit/)
  assert.match(html, /Invalid</)
  assert.match(html, /Missing</)
})

test("curve uses backend fit across observed sample range and retains all reported flags", () => {
  const result = { fit: { slope: 0.5, intercept: 1, r2: 0.92 }, samples: {
    x: { conc_ng_ml: 2, cv_pct: null, flags: [] }, y: { conc_ng_ml: 4, cv_pct: 25, flags: ["above", "cv"] },
  } }
  assert.deepEqual(fittedLine(result), [{ x: 2, y: 2 }, { x: 4, y: 3 }])
  assert.deepEqual(fittedLine({ fit: result.fit, samples: { x: { conc_ng_ml: null } } }), [])
  const html = renderToStaticMarkup(<Measurements result={result}/>)
  for (const s of ["Fitted values at range limits", "Fitted OD", "Mean (ng/mL)", "above, cv", "Missing"]) assert.ok(html.includes(s), s)
})

test("kinetic plot uses actual time deltas, keeps read gaps and supports per-plate paired reads", () => {
  const plate = { plate: "K", read_2: { at: "2026-12-01T10:01:30Z", readings: { A1: 0.4 } },
    read_1: { at: "2026-12-01T10:00:00Z", readings: { A1: 0.1 } }, rates: { A1: 0.2 } }
  const reads = readsFor(plate)
  assert.deepEqual(reads.map((_, i) => elapsedMinutes(reads, i)), [0, 1.5])
  assert.equal(elapsedMinutes([{ ...reads[0], at: undefined }, reads[1]], 1), undefined)
  const partial = readsFor({ reads: [{ at: plate.read_1.at }, plate.read_2] })
  assert.equal(elapsedMinutes(partial, 1), 1.5)
  assert.deepEqual(partial[0].readings, {})
  const html = renderToStaticMarkup(<Measurements result={{ plates: [plate] }}/>)
  for (const s of ["Kinetic trace", "Kinetic observations", "2026-12-01T10:01:30Z", ">1.5<", ">0.4<"]) assert.ok(html.includes(s), s)
  assert.deepEqual(readsFor({ reads: [plate.read_1, plate.read_2] }), reads)
})

test("trace joins source, action and cited events; reports missing output keys and unresolved evidence", () => {
  const spec = wire("ExperimentSpec")(fixture("ExperimentSpec"))
  const plan = wire("WorkflowPlan")(fixture("WorkflowPlan"))
  const event = wire("ExecutionEvent")(fixture("ExecutionEvent"))
  const report = { ...base, evidence_by_requirement: { r1: [event.event_id, "missing-reference"], r2: [] } }
  const html = renderToStaticMarkup(<TraceView report={report} data={{ spec, plan, events: { [event.event_id]: event }, stream: "Contract fixture", notices: [] }}/>)
  for (const s of [spec.requirements[0].source.quote, plan.actions[0].action_id, event.kind, event.timestamp,
    'href="#report-evidence-0"', 'id="report-evidence-0"', "Referenced record unavailable", "Missing evidence", "Missing required outputs", "carrier_retracted"]) assert.ok(html.includes(s), s)
})
