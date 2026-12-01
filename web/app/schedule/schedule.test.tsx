import assert from "node:assert/strict"
import test from "node:test"
import { renderToStaticMarkup } from "react-dom/server"
import type { Interval, WorkflowPlan } from "../../src/client/contracts.generated"
import { bundledFixture, loadSchedule } from "./data"
import { ScheduleChart } from "./schedule-chart"
import { timeline } from "./timeline"

const interval = (action_id: string, start_s: number, end_s: number, ...resources: string[]): Interval =>
  ({ action_id, start_s, end_s, resources })
const plan: WorkflowPlan = {
  experiment_id: "timing-example", plan_version: "v2", reason: "Synthetic scheduling test",
  actions: ["first", "second"].map(action_id => ({ action_id, kind: "compute", operation: "check", requirement_ids: ["req"] })),
}
const baseline = [interval("first", 0, 10, "slot"), interval("second", 10, 14, "desk")]
function document(intervals: Interval[], reference = baseline) {
  return { basis: "estimated" as const, baseline: reference, intervals, plan_version: "v2" }
}

test("canonical fixture renders labelled equal finishes from the frozen interval data", () => {
  const html = renderToStaticMarkup(<ScheduleChart data={bundledFixture} />)
  for (const label of ["LOCAL MOCK", "FIXTURE", "Estimated timeline", "Baseline", "Optimization candidate",
    "reader", "close-carrier", "0 s – 1 s", "Same finish time"]) assert.ok(html.includes(label), label)
  assert.doesNotMatch(html, /observed interval times/i)
})

test("finish difference uses the common origin, including idle time; parallel resources are independent", () => {
  const result = timeline(document([interval("second", 7, 11, "desk"), interval("first", 2, 12, "slot")]), plan)
  assert.equal(result.difference, -2)
  assert.deepEqual(result.candidate.rows.map(row => row.issues), [[], []])
  assert.equal(timeline(document([interval("first", 0, 10), interval("second", 15, 19)]), plan).difference, 5)
})

test("nested intervals flag both claimants of each shared resource, ignoring adjacency and zero-duration milestones", () => {
  const { candidate, baseline: reference, difference } = timeline(document([
    interval("second", 10, 11, "a"), interval("first", 0, 10, "a", "b"),
    interval("second", 1, 2, "b", "b"), interval("second", 2, 2, "a"), interval("second", 4, 9, "a"),
  ]), plan)
  assert.deepEqual(candidate.rows.map(row => row.issues.length), [2, 1, 0, 1, 0])
  assert.match(candidate.rows[0].issues[0], /b overlaps at 1 s–2 s with second/)
  assert.ok(reference.rows.every(row => !row.issues.length))
  assert.equal(difference, null)
})

test("resolves allowed start windows separately for each alternative, including both boundaries", () => {
  for (const edge of ["start", "end"] as const) {
    const timedPlan = structuredClone(plan)
    const offset = edge === "start" ? 0 : 10
    timedPlan.actions[1].window = { anchor_action_id: "first", anchor_edge: edge, earliest_s: 2, latest_s: 3 }
    const first = interval("first", 0, 10)
    const reference = [first, interval("second", offset + 2, offset + 4)]
    const candidate = [interval("first", 1, 11), interval("second", offset + 4, offset + 5)]
    const result = timeline(document(candidate, reference), timedPlan)
    assert.deepEqual(result.candidate.rows[1].window, { start: offset + 3, end: offset + 4 })
    assert.deepEqual(result.baseline.rows[1].window, { start: offset + 2, end: offset + 3 })
    assert.equal(result.difference, result.candidate.finish! - result.baseline.finish!)
    for (const start of [offset + 2.9, offset + 4.1]) {
      const missed = timeline(document([candidate[0], interval("second", start, start + 1)], reference), timedPlan)
      assert.match(missed.candidate.rows[1].issues.join(" "), /outside the allowed window/)
      assert.equal(missed.difference, null)
    }
    const ambiguous = timeline(document([...reference, first], reference), timedPlan)
    assert.match(ambiguous.candidate.rows.at(-1)!.issues.join(" "), /unique anchor/)
  }
})

test("empty, partial, duplicated, mismatched and inverted inputs cannot produce savings", () => {
  assert.equal(timeline(document([]), plan).candidate.finish, null)
  for (const candidate of [[], baseline.slice(1), [...baseline, baseline[0]]]) {
    assert.equal(timeline(document(candidate), plan).difference, null)
  }
  assert.equal(timeline(document([baseline[0]], [baseline[0]]), plan).difference, null)
  assert.throws(() => timeline(document([interval("first", 10, 2)]), plan), /Invalid interval/)
  assert.throws(() => timeline(document(baseline), { ...plan, plan_version: "different" }), /versions differ/)
})

test("fixture refresh reads the canonical fixture endpoints through the shared client", async t => {
  const paths: string[] = []
  t.mock.method(globalThis, "fetch", async (path: string) => {
    paths.push(path)
    return Response.json(path.endsWith("Schedule") ? bundledFixture.schedule : bundledFixture.plan)
  })
  const data = await loadSchedule("", "")
  assert.deepEqual(paths.sort(), ["/api/fixtures/Schedule", "/api/fixtures/WorkflowPlan"])
  assert.deepEqual(data, bundledFixture)
})

test("experiment route preserves mode, selected version and observed or estimated basis over GET", async t => {
  let basis = "observed"
  const urls: string[] = []
  const versions = [{ ...plan, plan_version: "v1" }, plan]
  t.mock.method(globalThis, "fetch", async (url: string, init: RequestInit) => {
    assert.equal(init.method, "GET")
    urls.push(url)
    if (url.endsWith("/versions")) return Response.json({ versions })
    if (url.includes("/schedule?")) return Response.json({
      ...document([interval("first", 0, 10, "slot"), interval("second", 4, 8, "desk")]),
      basis, plan_version: new URL(url, "http://localhost").searchParams.get("plan_version"),
    })
    return Response.json({ experiment_id: plan.experiment_id, protocol_text: "Timing test", mode: "platform", spec: null })
  })
  const observed = await loadSchedule(plan.experiment_id, "v1")
  const html = renderToStaticMarkup(<ScheduleChart data={observed} />)
  for (const label of ["Observed timeline", "PLATFORM SIMULATION", "4 s earlier", "Observed change from baseline"])
    assert.ok(html.includes(label), label)
  assert.ok(!html.includes("FIXTURE"))
  basis = "estimated"
  const estimated = await loadSchedule(plan.experiment_id, "")
  assert.equal(estimated.plan.plan_version, "v2")
  assert.equal(estimated.chart.difference, -4)
  assert.match(renderToStaticMarkup(<ScheduleChart data={estimated} />), /Estimated timeline/)
  assert.deepEqual(urls.filter(url => url.includes("/schedule?")), [
    "/api/experiments/timing-example/schedule?plan_version=v1", "/api/experiments/timing-example/schedule?plan_version=v2",
  ])
  await assert.rejects(loadSchedule(plan.experiment_id, "missing"), /revision missing is unavailable/)
  assert.ok(urls.every(url => url.startsWith("/api/experiments/timing-example")))
})

test("unavailable scheduler surfaces the backend failure and never substitutes the fixture", async t => {
  t.mock.method(globalThis, "fetch", async (url: string) => {
    if (url.endsWith("/versions")) return Response.json({ versions: [plan] })
    if (url.includes("/schedule?")) return Response.json({ code: "unavailable", message: "Scheduling unavailable" }, { status: 503 })
    assert.equal(url, "/api/experiments/timing-example")
    return Response.json({ experiment_id: plan.experiment_id, protocol_text: "Timing test", mode: "local_mock", spec: null })
  })
  await assert.rejects(loadSchedule(plan.experiment_id, "v2"), /Scheduling unavailable/)
})
