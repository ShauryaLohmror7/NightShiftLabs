const { test } = require("node:test");
const assert = require("node:assert/strict");
const { summarize } = require("./capture_timing.cjs");

const at = seconds => new Date(Date.UTC(2026, 11, 1, 0, 0, seconds)).toISOString();
function event(device, kind, seconds) {
  return {
    run_id: "r", plan_version: "v", device_id: device, source: "platform", timestamp: at(seconds),
    event_id: device + kind, action_id: device, kind: "instrument.operation." + kind, payload: { operation: "test" },
  };
}

test("three simultaneous instrument lanes count their shared time once; an unmatched start is a point", () => {
  const events = [
    event("a", "started", 1), event("b", "started", 2), event("c", "started", 3),
    event("c", "completed", 4), event("b", "completed", 5), event("a", "completed", 6),
    event("d", "started", 7),
  ].map((e, i) => ({ ...e, sequence: i + 1 }));
  const summary = summarize({ source: "platform", events, timeline: [], start_time: at(0), end_time: at(10) });
  assert.equal(summary.operation_pairs, 3);
  assert.equal(summary.observed_device_overlap_s, 3);
  assert.equal(summary.operation_union_s, 5);
  assert.equal(summary.wall_clock_s, 10);
  assert.equal(summary.outside_bars_s, 5);
  assert.equal(summary.longest_uncovered_s, 4);
  assert.equal(summary.overlaps.length, 3);
});

test("incomplete capture preserves unavailable wall clock, gaps and instrument overlap", () => {
  const summary = summarize({ source: "platform", events: [], timeline: [], start_time: at(0) });
  for (const key of ["wall_clock_s", "operation_union_s", "observed_device_overlap_s", "outside_bars_s"]) {
    assert.equal(summary[key], null);
  }
});
