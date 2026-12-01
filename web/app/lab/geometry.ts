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

export type Group = (typeof stations)[number]["group"]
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

export function carriageAnchor(location: string): Point | null {
  const nest = stations.find(station => station.id === location)
  return nest ? [-nest.rail / 100, 0.16, 1.7] : null
}

type Finish = "body" | "panel" | "trim" | "metal" | "nest" | "copper"
export const finishes: Record<Finish, [string, string, string]> = {
  // top, front, right side
  copper: ["#e8a079", "#b66b48", "#8d4c32"],
  body: ["#e0e9df", "#afc8bb", "#759a90"],
  panel: ["#46736e", "#315f5b", "#244946"],
  trim: ["#94c1b2", "#779e93", "#567e73"],
  metal: ["#668a83", "#365952", "#274a47"],
  nest: ["#305451", "#426760", "#385950"],
}
export type Mechanism = "reader carrier" | "left clamp" | "right clamp" | "shaker deck"
export type Mechanisms = { orbit?: Point; carrier?: "extended" | "retracted"; clamp?: "secured" | "released" }

export function mechanismOffset(kind: Mechanism, state?: Mechanisms): Point | null {
  if (!state) return [0, 0, 0] // Station reference only.
  if (kind === "reader carrier") return state.carrier ? [0, 0, state.carrier === "extended" ? 0 : -1.05] : null
  const orbit = state.orbit ?? [0,0,0]
  if (kind === "shaker deck") return [orbit[0],0,orbit[2]]
  return state.clamp ? [orbit[0] + (state.clamp === "released" ? (kind === "left clamp" ? -0.13 : 0.13) : 0), 0, orbit[2]] : null
}

export type Part = { mechanism?: Mechanism; center: Point; size: Point; finish: Finish; round?: boolean; yaw?: number }

// Distinctive schematic envelopes, access openings and fixed empty nest pads.
const box = (center: Point, size: Point, finish: Finish): Part => ({ center, size, finish })
const bench = box([0, -0.15, 0.26], [22.1, 0.3, 3.7], "metal")
const rail = box([0, 0.08, 1.7], [10, 0.16, 0.21], "trim")
export const benchParts = [bench, rail,
  box([0, -0.05, 2.10], [22.05, 0.04, 0.04], "trim"),
  ...[-1, 1].map(side => box([0, 0.16, 1.7 + side * 0.085], [10, 0.045, 0.042], "metal")),
  ...[-4.7, -3.1, -1.5, 0, 1.5, 3.1, 4.7].map(x => box([x, 0.17, 1.7], [0.08, 0.012, 0.06], "panel")),
]
const drum = (center: Point, size: Point, finish: Finish): Part => ({ center, size, finish, round: true })
const vents = (x: number, y: number, z: number, width: number, count: number) =>
  Array.from({ length: count }, (_, i) => box([x, y + i * 0.11, z], [width, 0.036, 0.035], "panel"))

// A folded SCARA silhouette in drawing units. Only carriage travel can be resolved
// from a named station. Joint angles and finger spacing are illustrative.
export const armParts: Part[] = [
  box([0, 0.13, 0], [1.12, 0.26, 0.57], "metal"),
  drum([0, 0.41, 0], [0.64, 0.34, 0.6], "panel"),
  box([0, 1.25, 0], [0.42, 1.62, 0.42], "body"),
  box([0, 1.25, 0.22], [0.18, 1.5, 0.04], "metal"),
  ...[-1, 1].map(side => box([side * 0.18, 1.25, 0.23], [0.025, 1.49, 0.024], "trim")),
  drum([0, 1.91, 0], [0.61, 0.27, 0.61], "panel"),
  { ...box([0.60, 1.94, -0.22], [1.34, 0.24, 0.34], "body"), yaw: 0.35 },
  { ...box([0.60, 2.065, -0.22], [1.01, 0.035, 0.21], "trim"), yaw: 0.35 },
  drum([1.20, 2.135, -0.44], [0.30, 0.07, 0.30], "metal"),
  drum([1.20, 1.95, -0.44], [0.51, 0.34, 0.51], "copper"),
  { ...box([0.77, 1.73, -0.77], [1.18, 0.19, 0.29], "body"), yaw: -0.65 },
  drum([0.32, 1.63, -1.11], [0.32, 0.28, 0.32], "panel"),
  box([0.32, 1.42, -1.11], [0.59, 0.16, 0.23], "metal"),
  ...[-1, 1].map(side => box([0.32 + side * 0.25, 1.26, -1.11], [0.075, 0.21, 0.18], "copper")),
]

const openArmParts = armParts.map((part, i) => i < armParts.length - 2 ? part : {
  ...part, center: [part.center[0] + (i === armParts.length - 1 ? 0.10 : -0.10), part.center[1], part.center[2]] as Point,
})
export const armForGrip = (value: unknown) => value === "open" || value === 133 ? openArmParts : armParts

export const descriptions: Record<Group, string> = {
  hettich: "The swing-out rotor has two positions. The robotic door gives the arm access to the selected position.",
  vspin: "The arm serves the Access2 stage. The loader carries a plate between the stage and either rotor bucket.",
  reader: "The extended carrier is the loading nest. The Infinite 200 Pro reads absorbance with the carrier retracted.",
  shaker: "Side clamps secure a plate on the mixing platform of the BioShake 3000-T elm.",
  stand: "Four passive nests hold incoming and outgoing plates. The stand has no device connector.",
  stx: "The storage mechanism serves five cassettes of 22 levels. The arm reaches the transfer station.",
}

const bodies: Record<Group, Part[]> = {
  hettich: [
    box([0, 0.87, -0.54], [2.26, 1.74, 1.55], "body"),
    drum([0, 1.76, -0.54], [1.96, 0.18, 1.42], "trim"),
    drum([0, 1.86, -0.54], [1.5, 0.05, 1.11], "body"),
    box([0, 0.16, 0.24], [2.05, 0.08, 0.05], "trim"),
    box([0.60, 1.42, 0.25], [0.59, 0.20, 0.04], "metal"),
    box([0.60, 1.42, 0.28], [0.43, 0.105, 0.018], "panel"),
    ...vents(-0.88, 0.70, 0.25, 0.25, 5),
    box([0, 0.86, 0.26], [1.32, 0.76, 0.09], "panel"),
  ],
  vspin: [
    box([-0.44, 0.99, -0.56], [1.49, 1.98, 1.38], "body"),
    box([0.60, 0.74, -0.34], [0.78, 1.48, 1.42], "trim"),
    drum([-0.44, 2.00, -0.56], [1.27, 0.08, 1.15], "panel"),
    box([0.65, 1.34, 0.39], [0.50, 0.15, 0.06], "panel"),
    box([0.59, 0.49, 0.41], [0.56, 0.49, 0.035], "metal"),
    box([0.59, 0.55, 0.44], [0.46, 0.22, 0.02], "panel"),
    ...vents(-0.42, 1.34, 0.15, 0.92, 3),
    box([-0.42, 0.80, 0.16], [1.13, 0.61, 0.12], "panel"),
  ],
  reader: [
    box([0, 0.77, -0.56], [2.12, 1.54, 1.44], "body"),
    box([0, 1.43, -0.56], [2.15, 0.38, 1.45], "panel"),
    box([0, 1.67, -0.56], [1.91, 0.1, 1.27], "body"),
    box([0, 1.07, 0.17], [2.04, 0.045, 0.055], "trim"),
    box([-0.61, 1.45, 0.18], [0.63, 0.11, 0.03], "trim"),
    ...vents(0.82, 0.72, 0.18, 0.22, 4),
    box([0, 0.66, 0.20], [1.4, 0.38, 0.12], "panel"),
  ],
  shaker: [
    box([0, 0.23, -0.09], [1.38, 0.46, 1.85], "trim"),
    box([0, 0.52, -0.38], [1.20, 0.12, 1.11], "panel"),
    ...([-1, 1] as const).map((side): Part => ({
      ...box([side * 0.49, 0.58, 0.61], [0.13, 0.22, 0.63], "metal"),
      mechanism: side < 0 ? "left clamp" : "right clamp",
    })),
  ],
  stand: [box([0, 0.18, 0.50], [5.20, 0.36, 1.38], "trim")],
  stx: [
    box([0, 1.50, -0.62], [1.88, 3.0, 1.62], "body"),
    ...vents(0, 2.80, 0.205, 1.5, 2),
    box([-0.36, 0.48, 0.22], [0.65, 0.26, 0.045], "panel"),
    box([-0.36, 0.48, 0.25], [0.47, 0.15, 0.026], "trim"),
    box([0, 1.79, 0.21], [1.44, 1.93, 0.06], "trim"),
    box([0.59, 1.79, 0.29], [0.06, 0.57, 0.10], "metal"),
    ...vents(-0.12, 2.23, 0.26, 0.88, 4),
    box([0, 0.60, 0.23], [1.18, 0.46, 0.1], "panel"),
  ],
}

export const instruments = (Object.keys(groups) as Group[]).map(group => {
  const nests = stations.filter(station => station.group === group)
  const x = nests.reduce((sum, nest) => sum + nestAnchor(nest.benchY)[0], 0) / nests.length
  const parts = bodies[group].map((part): Part => ({
    ...part, center: [x + part.center[0], part.center[1], part.center[2]],
  }))
  for (const nest of nests) {
    const [nx, , nz] = nestAnchor(nest.benchY)
    const offset = parts.length
    parts.push(box([nx, 0.23, nz], [1.05, 0.46, 0.79], "trim"))
    parts.push(box([nx, 0.495, nz], [0.85, 0.07, 0.59], "nest"))
    if (group === "shaker") parts[parts.length-1].mechanism = "shaker deck"
    if (group === "reader") for (const part of parts.slice(offset)) part.mechanism = "reader carrier"
  }
  const fixed = parts.filter(part => !part.mechanism)
  const moving = (["reader carrier", "left clamp", "right clamp", "shaker deck"] as const)
    .map(kind => ({ kind, parts: parts.filter(part => part.mechanism === kind) })).filter(item => item.parts.length)
  return { group, x, parts, fixed, moving, ...groups[group] }
})
