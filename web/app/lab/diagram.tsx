import { memo } from "react"
import { armForGrip, benchParts, finishes, instruments, mechanismOffset, type Mechanisms, project, type Group, type Part, type Point } from "./geometry"

// Match SVG attributes across the server and browser math libraries.
const pointText = (point: [number, number]) => point.map(v => v.toFixed(3)).join(",")

function Solid({ part }: { part: Part }) {
  const { center: [x, y, z], size: [w, h, d], finish } = part
  const [top, front, side] = finishes[finish]
  const corner = (dx: number, dy: number, dz: number) =>
    pointText(project([x + (dx*w*Math.cos(part.yaw ?? 0) + dz*d*Math.sin(part.yaw ?? 0))/2, y + dy*h/2,
      z + (dz*d*Math.cos(part.yaw ?? 0) - dx*w*Math.sin(part.yaw ?? 0))/2]))
  if (part.round) {
    const rim = (bottom: boolean) => Array.from({ length: 24 }, (_, i) => {
      const angle = 2 * Math.PI * i / 24
      return pointText(project([x + w/2 * Math.cos(angle), y + (bottom ? -h : h)/2, z + d/2 * Math.sin(angle)]))
    })
    const lid = rim(false), base = rim(true)
    return <g><polygon fill={side} points={base.join(" ")} />
      {lid.map((point, i) => <polygon key={i} fill={front}
        points={[point, lid[(i+1)%24], base[(i+1)%24], base[i]].join(" ")} />)}
      <polygon fill={top} stroke={side} strokeWidth=".7" points={lid.join(" ")} /></g>
  }
  const a = corner(-1, 1, -1), b = corner(1, 1, -1)
  const c = corner(1, 1, 1), e = corner(-1, 1, 1)
  const f = corner(1, -1, 1)
  return <g stroke="#375951" strokeWidth=".7" strokeLinejoin="round">
    <polygon fill={side} points={[b, c, f, corner(1, -1, -1)].join(" ")} />
    <polygon fill={front} points={[e, c, f, corner(-1, -1, 1)].join(" ")} />
    <polygon fill={top} points={[a, b, c, e].join(" ")} />
  </g>
}

const Assembly = memo(function Assembly({ parts }: { parts: Part[] }) {
  return <>{parts.map((part, i) => <Solid key={i} part={part} />)}</>
})

export default memo(function Diagram({ mechanisms, measured = false, observed, selected, onSelect }: {
  mechanisms?: Mechanisms; measured?: boolean; observed?: Set<Group>; selected?: Group | null; onSelect?: (group: Group) => void
}) {
  const [bench, rail] = benchParts
  const railLabel: Point = [0, 0, 1.7]
  const [rx, ry] = project(railLabel)
  return <svg viewBox="0 0 1080 330" role="img" aria-labelledby="lab-diagram-title lab-diagram-desc">
    <title id="lab-diagram-title">Workcell schematic seen from the PF400 rail</title>
    <desc id="lab-diagram-desc">Six station groups on one side of the rail. The station register lists the nine nest coordinates.</desc>
    <Solid part={bench} />
    {instruments.map(({ group, x, label, parts, fixed, moving }) => {
      const highest = Math.max(...parts.map(p => p.center[1] + p.size[1] / 2))
      const [lx, ly] = project([x, highest, -0.55])
      return <g key={group} onClick={() => onSelect?.(group)} style={{ cursor: onSelect ? "pointer" : undefined }}>
        {selected===group && <ellipse cx={lx} cy={project([x,0,0])[1]} rx="61" ry="15" fill="#ffc48b" fillOpacity=".14" stroke="#e0ae78" strokeDasharray="3 4"/>}
        <Assembly parts={fixed} />
        {moving.map(({ kind, parts }) => {
          const offset = mechanismOffset(kind, mechanisms)
          if (!offset) return null
          const [sx, sy] = project(offset)
          return <g key={kind} transform={`translate(${sx-540} ${sy-204})`}><Assembly parts={parts}/></g>
        })}
        {selected === group && <path d={`M${lx-22},45 h44`} stroke="#e2ece4" />}
        {measured && group === "reader" && <path d={`M${lx},42 l5,5 -5,5 -5,-5 z`} fill="#ffb57d" />}
        {observed?.has(group) && <circle cx={lx} cy="48" r="3" fill="#ffb57d" />}
        <path d={`M${lx},52 V${ly - 8}`} stroke="#72938b" strokeWidth="1" strokeDasharray="2 4" />
        <text x={lx} y="39" textAnchor="middle" fill="#ecf1e7" fontSize="16">{label}</text>
      </g>
    })}
    <Solid part={rail} />
    <path d={`M${rx},${ry + 5} v24`} stroke="#84a79c" />
    <text x={rx} y={ry + 50} textAnchor="middle" fill="#cee2d5" fontSize="16">PreciseFlex 400 rail</text>
  </svg>
})

export function ArmDrawing({ position, grip }: { position: Point; grip: unknown }) {
  const [x, y] = project(position)
  return <g transform={`translate(${x - 540} ${y - 204})`}>
    <Assembly parts={armForGrip(grip)} />
    {typeof grip === "string" && <text x="540" y="227" fill="#ffbf90" textAnchor="middle" fontSize="13">Gripper · {grip}</text>}
  </g>
}
