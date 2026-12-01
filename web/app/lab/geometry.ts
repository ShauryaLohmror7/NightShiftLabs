// DEVICES.md, “The workcell”. Only bench Y and rail travel below are in millimetres.
export const stations = [
  { id: "HETTICH", group: "hettich", site: "Rotor door", benchY: 950, rail: 500 },
  { id: "VSPIN_LOADER", group: "vspin", site: "Access2 loader stage", benchY: 550, rail: 500 },
  { id: "READER", group: "reader", site: "Extended carrier", benchY: 150, rail: 150 },
  { id: "BIOSHAKE", group: "shaker", site: "Shaker nest", benchY: -110, rail: -110 },
  { id: "OUT_2", group: "stand", site: "Output nest 2", benchY: -295, rail: -295 },
  { id: "OUT_1", group: "stand", site: "Output nest 1", benchY: -430, rail: -430 },
  { id: "IN_2", group: "stand", site: "Input nest 2", benchY: -565, rail: -500 },
  { id: "IN_1", group: "stand", site: "Input nest 1", benchY: -700, rail: -500 },
  { id: "STX_TRANSFER", group: "stx", site: "Transfer station", benchY: -950, rail: -500 },
] as const

type Group = (typeof stations)[number]["group"]
export type Point = readonly [number, number, number]
// B10 supplies sampled display points with evidence; the renderer never resolves events.
export type DrawingMarker = {
  id: string
  kind: "plate" | "robot"
  position: Point
}

export const groups: Record<Group, { label: string; name: string }> = {
  hettich: { label: "SBS 300", name: "Hettich SBS 300 Robotic" },
  vspin: { label: "VSpin", name: "Agilent VSpin with Access2" },
  reader: { label: "Infinite 200 Pro", name: "Tecan Infinite 200 Pro" },
  shaker: { label: "BioShake", name: "BioShake 3000-T elm" },
  stand: { label: "Plate stand", name: "Plate stand" },
  stx: { label: "STX110", name: "Liconic STX110" },
}

// Schematic display axes: x points toward the incubator, y up, z toward the rail.
function nestAnchor(benchY: number): Point {
  return [-benchY / 100, 0.53, 0.67]
}

export function stationAnchor(location: string): Point | null {
  const nest = stations.find(station => station.id === location)
  return nest ? nestAnchor(nest.benchY) : null
}

export function project([x, y, z]: Point): [number, number] {
  return [540 + 44 * x - 14 * z, 204 + 1.8 * x - 42 * y + 22 * z]
}

type Finish = "body" | "panel" | "trim" | "metal" | "nest"
export const finishes: Record<Finish, [string, string, string]> = {
  // top, front, right side
  body: ["#e0e9df", "#afc8bb", "#759a90"],
  panel: ["#46736e", "#315f5b", "#244946"],
  trim: ["#94c1b2", "#779e93", "#567e73"],
  metal: ["#668a83", "#365952", "#274a47"],
  nest: ["#305451", "#426760", "#385950"],
}
export type Part = { center: Point; size: Point; finish: Finish }

// Distinctive schematic envelopes, access openings and fixed empty nest pads.
const box = (center: Point, size: Point, finish: Finish): Part => ({ center, size, finish })
const bench = box([0, -0.15, 0.26], [22.1, 0.3, 3.7], "metal")
const rail = box([0, 0.08, 1.7], [10, 0.16, 0.21], "trim")
export const benchParts = [bench, rail]
const bodies: Record<Group, Part[]> = {
  hettich: [
    box([0, 0.87, -0.54], [2.26, 1.74, 1.55], "body"),
    box([0, 1.79, -0.54], [2.16, 0.1, 1.47], "trim"),
    box([0, 0.86, 0.26], [1.32, 0.76, 0.09], "panel"),
  ],
  vspin: [
    box([-0.44, 0.99, -0.56], [1.49, 1.98, 1.38], "body"),
    box([0.60, 0.74, -0.34], [0.78, 1.48, 1.42], "trim"),
    box([-0.42, 0.80, 0.16], [1.13, 0.61, 0.12], "panel"),
  ],
  reader: [
    box([0, 0.77, -0.56], [2.12, 1.54, 1.44], "body"),
    box([0, 1.55, -0.56], [2.08, 0.13, 1.42], "panel"),
    box([0, 0.66, 0.20], [1.4, 0.38, 0.12], "panel"),
  ],
  shaker: [
    box([0, 0.23, -0.09], [1.38, 0.46, 1.85], "trim"),
    box([0, 0.52, -0.38], [1.20, 0.12, 1.11], "panel"),
  ],
  stand: [box([0, 0.18, 0.50], [5.20, 0.36, 1.38], "trim")],
  stx: [
    box([0, 1.50, -0.62], [1.88, 3.0, 1.62], "body"),
    box([0, 1.79, 0.21], [1.44, 1.93, 0.06], "trim"),
    box([0, 0.60, 0.23], [1.18, 0.46, 0.1], "panel"),
  ],
}

export const instruments = (Object.keys(groups) as Group[]).map(group => {
  const nests = stations.filter(station => station.group === group)
  const x = nests.reduce((sum, nest) => sum + nestAnchor(nest.benchY)[0], 0) / nests.length
  const parts = bodies[group].map(({ center: [dx, y, z], size, finish }) =>
    box([x + dx, y, z], size, finish))
  for (const nest of nests) {
    const [nx, , nz] = nestAnchor(nest.benchY)
    parts.push(box([nx, 0.23, nz], [1.05, 0.46, 0.79], "trim"))
    parts.push(box([nx, 0.495, nz], [0.85, 0.07, 0.59], "nest"))
  }
  return { group, x, parts, ...groups[group] }
})
