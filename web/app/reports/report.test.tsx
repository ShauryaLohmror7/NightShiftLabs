import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { renderToStaticMarkup } from "react-dom/server"
import type { ExperimentResult } from "../../src/client/contracts.generated"
import { wire } from "../../src/client/wire"
import { ApiError } from "../../src/client/transport"
import { elapsedMinutes, fittedLine, readsFor } from "./measurements"
import { calibrationRows } from "./calibration"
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

test("Level 3 uses the selected read, the official well map, and the reported blank and coefficients", () => {
  const raw = { A: { A2: 1, B2: 3, A9: 5, B9: 9, A10: 100 }, B: { A2: 3, B2: 9, A9: 13, B9: 17 } }
  const plate = { protocol: "L3", raw, blank: 2, fit: { slope: 0.125, intercept: -1 } }
  const means = calibrationRows({ ...plate, used: "mean" })
  assert.equal(means.length, 8)
  assert.deepEqual(means[0], { concentration: 10, column: 2, rowA: 0, rowB: 4, fitted: 0.25 })
  assert.deepEqual(means[7], { concentration: 80, column: 9, rowA: 7, rowB: 11, fitted: 9 })
  assert.equal(means[1].rowA, undefined)
  assert.equal(calibrationRows({ ...plate, used: "A" })[0].rowA, -1)
  assert.equal(calibrationRows({ ...plate, used: "B" })[0].rowB, 7)
  const incomplete = { ...plate, used: "mean", fit: {}, raw: { A: { A2: 0, B2: 0 }, B: { A2: 0 } } }
  assert.deepEqual(calibrationRows(incomplete)[0], { concentration: 10, column: 2, rowA: -2, rowB: undefined, fitted: undefined })
  for (const invalid of [{ ...plate, used: "unknown" }, { ...plate, used: "A", blank: null },
    { ...plate, used: "A", protocol: "L2" }, { ...plate, used: "mean", raw: {} }]) assert.deepEqual(calibrationRows(invalid), [])
})

test("published Level 3 shows all 16 corrected measurements and reproduces its reported regression", () => {
  const path = "../../../evidence/platform/level-3/284c8156-23b4-4280-adc2-397b3638ee56.json"
  const { reported_result: plate } = JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"))
  const standards = calibrationRows(plate)
  assert.equal(standards.length, 8)
  const points = standards.flatMap(row => [row.rowA, row.rowB].map(value => {
    assert.equal(typeof value, "number")
    return { x: row.concentration, y: value! }
  }))
  const mean = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length
  const mx = mean(points.map(p => p.x)), my = mean(points.map(p => p.y))
  const slope = mean(points.map(p => (p.x - mx) * (p.y - my))) / mean(points.map(p => (p.x - mx) ** 2))
  const intercept = my - slope * mx
  const residual = mean(points.map(p => (p.y - slope * p.x - intercept) ** 2))
  const r2 = 1 - residual / mean(points.map(p => (p.y - my) ** 2))
  assert.ok(Math.abs(slope - plate.fit.slope) < 1e-12 && Math.abs(intercept - plate.fit.intercept) < 1e-12)
  assert.ok(Math.abs(r2 - plate.fit.r2) < 1e-12)
  for (const row of standards) assert.ok(Math.abs(row.fitted! - (slope * row.concentration + intercept)) < 1e-12)
  assert.match(renderToStaticMarkup(<Measurements result={plate}/>), /Calibration wells and exact values/)
})
