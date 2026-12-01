import { benchParts, finishes, instruments, project, type Part, type Point } from "./geometry"

function Solid({ part }: { part: Part }) {
  const { center: [x, y, z], size: [w, h, d], finish } = part
  const [top, front, side] = finishes[finish]
  const corner = (dx: number, dy: number, dz: number) =>
    project([x + dx * w / 2, y + dy * h / 2, z + dz * d / 2]).join(",")
  const a = corner(-1, 1, -1), b = corner(1, 1, -1)
  const c = corner(1, 1, 1), e = corner(-1, 1, 1)
  const f = corner(1, -1, 1)
  return <g stroke="#375951" strokeWidth=".7" strokeLinejoin="round">
    <polygon fill={side} points={[b, c, f, corner(1, -1, -1)].join(" ")} />
    <polygon fill={front} points={[e, c, f, corner(-1, -1, 1)].join(" ")} />
    <polygon fill={top} points={[a, b, c, e].join(" ")} />
  </g>
}

export default function Diagram() {
  const [bench, rail] = benchParts
  const railLabel: Point = [0, 0, 1.7]
  const [rx, ry] = project(railLabel)
  return <svg viewBox="0 0 1080 330" role="img" aria-labelledby="lab-diagram-title lab-diagram-desc">
    <title id="lab-diagram-title">Workcell schematic seen from the PF400 rail</title>
    <desc id="lab-diagram-desc">Six station groups on one side of the rail. The station register lists the nine nest coordinates.</desc>
    <Solid part={bench} />
    {instruments.map(({ group, x, label, parts }) => {
      const highest = Math.max(...parts.map(p => p.center[1] + p.size[1] / 2))
      const [lx, ly] = project([x, highest, -0.55])
      return <g key={group}>
        {parts.map((part, i) => <Solid key={i} part={part} />)}
        <path d={`M${lx},52 V${ly - 8}`} stroke="#72938b" strokeWidth="1" strokeDasharray="2 4" />
        <text x={lx} y="39" textAnchor="middle" fill="#ecf1e7" fontSize="16">{label}</text>
      </g>
    })}
    <Solid part={rail} />
    <path d={`M${rx},${ry + 5} v24`} stroke="#84a79c" />
    <text x={rx} y={ry + 50} textAnchor="middle" fill="#cee2d5" fontSize="16">PreciseFlex 400 rail</text>
  </svg>
}
