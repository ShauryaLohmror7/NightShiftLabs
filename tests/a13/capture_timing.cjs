// Offline audit of the actual B01 Gantt bars. Run with the web package's tsx loader.
const { readFileSync } = require("node:fs");
require.extensions[".css"] = () => {};
const { captureIntervals } = require("../../web/app/schedule/capture-gantt.tsx");

function merged(ranges) {
  const result = [];
  for (const [a, b] of ranges.sort((x, y) => x[0] - y[0])) {
    if (b <= a) continue;
    const prev = result.at(-1);
    if (prev && a <= prev[1]) prev[1] = Math.max(prev[1], b);
    else result.push([a, b]);
  }
  return result;
}

const seconds = ranges => merged(ranges).reduce((sum, [a, b]) => sum + b - a, 0) / 1000;
const ranges = items => items.map(item => [item.start.at, item.end.at]);

function summarize(record) {
  if (record.source !== "platform") throw new Error("Expected an exported platform capture");
  const items = captureIntervals(record);
  const devices = new Set(record.events.filter(e => e.source === "platform" && e.kind.startsWith("instrument.operation."))
    .map(e => e.device_id));
  const ops = items.filter(item => devices.has(item.lane) && item.end);
  const forms = items.filter(item => item.lane === "Operator" && item.end);
  const server = items.find(item => item.lane === "Platform clock" && item.end);
  const overlaps = [];
  for (let i = 0; i < ops.length; i++) {
    const left = ops[i];
    for (let j = i + 1; j < ops.length; j++) {
      const right = ops[j];
      if (right.start.at >= left.end.at) break;
      const end = Math.min(left.end.at, right.end.at);
      if (left.lane !== right.lane && end > right.start.at) {
        overlaps.push({
          range: [right.start.at, end],
          event_sequences: [left, right].map(item => [item.start.sequence, item.end.sequence]),
          operations: [left, right].map(item => [item.lane, item.name]),
        });
      }
    }
  }

  let gaps = null;
  if (server) {
    gaps = [];
    let cursor = server.start.at;
    for (const [a, b] of merged(ranges([...forms, ...ops]))) {
      if (a >= server.end.at) break;
      if (a > cursor) gaps.push([cursor, a]);
      cursor = Math.max(cursor, b);
    }
    if (cursor < server.end.at) gaps.push([cursor, server.end.at]);
  }
  return {
    level: record.level, run: record.platform_run_id, status: record.workflow_status ?? record.status,
    wall_clock_s: server ? (server.end.at - server.start.at) / 1000 : null,
    operation_pairs: ops.length, operation_union_s: ops.length ? seconds(ranges(ops)) : null,
    operator_pairs: forms.length, operator_union_s: seconds(ranges(forms)),
    observed_device_overlap_s: ops.length ? seconds(overlaps.map(item => item.range)) : null,
    overlaps, outside_bars_s: gaps && seconds(gaps),
    longest_uncovered_s: gaps && Math.max(0, ...gaps.map(([a, b]) => b - a)) / 1000,
  };
}

module.exports = { summarize };
if (require.main === module) {
  for (const path of process.argv.slice(2)) console.log(JSON.stringify(summarize(JSON.parse(readFileSync(path, "utf8")))));
}
