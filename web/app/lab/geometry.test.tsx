import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { renderToStaticMarkup } from "react-dom/server"
import Diagram from "./diagram"
import { benchParts, groups, instruments, mechanismOffset, project, stationAnchor, stations, type Point } from "./geometry"

test("all documented nests match the organizer register, in rail-facing order", () => {
  const docs = readFileSync(new URL("../../../DEVICES.md", import.meta.url), "utf8")
  const rows = [...docs.matchAll(/^\| `(\w+)` \| [^|]+ \| (-?\d+) \| (-?\d+) \| `NEST_/gm)]
    .map(([, id, y, rail]) => ({ id, benchY: Number(y), rail: Number(rail) }))
    .sort((a, b) => b.benchY - a.benchY)
  assert.equal(rows.length, 9)
  assert.deepEqual(stations.map(({ id, benchY, rail }) => ({ id, benchY, rail })), rows)
  assert.equal(instruments.length, 6)
  assert.deepEqual(instruments.map(model => model.group), [...new Set(stations.map(s => s.group))])
})

test("both views share nest centers; unlocated or internal positions have no nest anchor", () => {
  for (const { id, group } of stations) {
    const anchor = stationAnchor(id)
    assert.ok(anchor)
    const nest = instruments.find(i => i.group === group)?.parts.find(part =>
      part.finish === "nest" && part.center[0] === anchor[0])
    assert.ok(nest)
    assert.equal(anchor[2], nest.center[2])
    assert.equal(anchor[1], nest.center[1] + nest.size[1] / 2)
  }
  for (const location of ["", "UNKNOWN", "STX_C1_L1", "HETTICH_POSITION_2", "VSPIN_BUCKET_1"]) {
    assert.equal(stationAnchor(location), null)
  }
})

test("drawing volume fits the fallback, and the carriage rail spans only its documented travel", () => {
  const [, rail] = benchParts
  assert.equal(rail.size[0], 10)
  const parts = [...benchParts, ...instruments.flatMap(model => model.parts)]
  for (const { center, size } of parts) {
    assert.ok(size.every(length => length > 0))
    for (const dx of [-1, 1]) for (const dy of [-1, 1]) for (const dz of [-1, 1]) {
      const point: Point = [center[0] + dx * size[0] / 2, center[1] + dy * size[1] / 2, center[2] + dz * size[2] / 2]
      const [x, y] = project(point)
      assert.ok(x > 0 && x < 1080 && y > 0 && y < 330)
    }
  }
})

test("server drawing includes six labelled groups and the rail without WebGL or JavaScript", () => {
  const html = renderToStaticMarkup(<Diagram />)
  for (const { label } of Object.values(groups)) assert.ok(html.includes('>' + label + '</text>'))
  assert.match(html, /PreciseFlex 400 rail<\/text>/)
  assert.match(html, /role="img" aria-labelledby=/)
  assert.doesNotMatch(html, /<canvas/)
})

test("every stationary assembly builds one finite, vertex-colored Three.js draw mesh", async () => {
  const { buildAssembly } = await import("./mesh")
  const { armParts } = await import("./geometry")
  for (const parts of [benchParts, ...instruments.map(i => i.parts), armParts]) {
    const mesh = buildAssembly(parts)
    try {
      mesh.computeBoundingSphere()
      assert.ok(mesh.boundingSphere && Number.isFinite(mesh.boundingSphere.radius))
      assert.equal(mesh.attributes.color.count, mesh.attributes.position.count)
      assert.ok(mesh.attributes.normal.count > 0)
      assert.equal(mesh.groups.length, 0)
    } finally { mesh.dispose() }
  }
})


test("observed endpoints determine reader travel and opposing clamp poses", () => {
  assert.equal(mechanismOffset("reader carrier", {}), null)
  assert.deepEqual(mechanismOffset("reader carrier", { carrier: "extended" }), [0, 0, 0])
  assert.ok(mechanismOffset("reader carrier", { carrier: "retracted" })![2] < 0)
  assert.equal(mechanismOffset("left clamp", { clamp: "secured" })![0], 0)
  assert.ok(mechanismOffset("left clamp", { clamp: "released" })![0] < 0)
  assert.ok(mechanismOffset("right clamp", { clamp: "released" })![0] > 0)
})
