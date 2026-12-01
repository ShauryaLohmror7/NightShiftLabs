import { Quaternion, Vector3 } from "three"
import type { Point } from "./geometry"
import type { TimedRoute } from "./route-continuity"

const amber = "#ffb46f"
function Linkage({ from, to, width }: { from: Point; to: Point; width: number }) {
  const offset = new Vector3(to[0] - from[0], to[1] - from[1], to[2] - from[2])
  const length = offset.length()
  if (length < .001) return null
  const rotation = new Quaternion().setFromUnitVectors(new Vector3(0, 1, 0), offset.normalize())
  return <mesh position={[(from[0]+to[0])/2, (from[1]+to[1])/2, (from[2]+to[2])/2]} quaternion={rotation}>
    <boxGeometry args={[width, length, width]}/><meshStandardMaterial color={amber} roughness={.5}/>
  </mesh>
}

// This overlay locates the tool using a schematic linkage. It never writes to the
// observed scene or determines the replay's measured plate or gripper state.
export function RouteModel({ sample }: { sample: TimedRoute }) {
  const { carriage, tool, plate, jaw } = sample
  const shoulder: Point = [carriage[0], tool[1] + .55, carriage[2]]
  const wrist: Point = [tool[0], tool[1] + .55, tool[2]]
  const dx = wrist[0] - shoulder[0], dz = wrist[2] - shoulder[2], distance = Math.hypot(dx, dz)
  const bend = Math.sqrt(Math.max(0, 1.65 ** 2 - distance ** 2 / 4))
  const elbow: Point = [(shoulder[0] + wrist[0]) / 2 - dz / (distance || 1) * bend,
    shoulder[1], (shoulder[2] + wrist[2]) / 2 + dx / (distance || 1) * bend]
  const gap = .29 + .09 * (jaw - 124) / 9
  return <group>
    <mesh position={carriage}><boxGeometry args={[1.07,.27,.54]}/><meshStandardMaterial color="#ce8e55"/></mesh>
    <Linkage from={carriage} to={[carriage[0],2.42,carriage[2]]} width={.25}/>
    <Linkage from={shoulder} to={elbow} width={.17}/><Linkage from={elbow} to={wrist} width={.14}/>
    {[shoulder, elbow, wrist].map((point, i) => <mesh position={point} key={i}>
      <cylinderGeometry args={[.15,.15,.23,18]}/><meshStandardMaterial color="#546c64"/></mesh>)}
    <Linkage from={wrist} to={[tool[0],tool[1]+.27,tool[2]]} width={.12}/>
    <mesh position={[tool[0],tool[1]+.27,tool[2]]}><boxGeometry args={[gap*2+.10,.12,.18]}/><meshStandardMaterial color={amber}/></mesh>
    {[-1,1].map(side => <mesh key={side} position={[tool[0]+side*gap,tool[1]+.15,tool[2]]}>
      <boxGeometry args={[.06,.21,.17]}/><meshStandardMaterial color={amber}/></mesh>)}
    {sample.heldAt === undefined && <mesh position={[plate[0],plate[1]+.06,plate[2]]}>
      <boxGeometry args={[.8,.12,.53]}/><meshStandardMaterial wireframe color="#ffca91"/></mesh>}
  </group>
}
