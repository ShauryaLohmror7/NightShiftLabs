"use client"

import { Canvas, useFrame, useThree } from "@react-three/fiber"
import { OrbitControls } from "@react-three/drei/core/OrbitControls"
import { OrthographicCamera } from "@react-three/drei/core/OrthographicCamera"
import { Html } from "@react-three/drei/web/Html"
import { memo, useEffect, useLayoutEffect, useMemo, useRef } from "react"
import { Group as ObjectGroup } from "three"
import { buildAssembly } from "./mesh"
import { armForGrip, benchParts, instruments, mechanismOffset, type Mechanisms, type DrawingMarker, type Group, type Part, type Point } from "./geometry"
import type { Arrow } from "./projection"
import styles from "./lab.module.css"

// Batch each rigid assembly into one draw call, including its access ports and vents.
const Assembly = memo(function Assembly({ parts, selected = false }: { parts: Part[]; selected?: boolean }) {
  const geometry = useMemo(() => buildAssembly(parts), [parts])
  useEffect(() => () => geometry.dispose(), [geometry])
  return <mesh geometry={geometry}>
    <meshStandardMaterial vertexColors roughness={0.57} metalness={0.16}
      emissive={selected ? "#22625c" : "#000000"} emissiveIntensity={0.28} />
  </mesh>
})

function MovingAssembly({ offset, parts, animate }: { offset: Point; parts: Part[]; animate: boolean }) {
  const mesh = useRef<ObjectGroup>(null)
  const initialized = useRef(false)
  const invalidate = useThree(state => state.invalidate)
  const [x, y, z] = offset
  useLayoutEffect(() => {
    if (!mesh.current) return
    if (!initialized.current || !animate) mesh.current.position.set(x, y, z)
    initialized.current = true
    invalidate()
  }, [x, y, z, animate, invalidate])
  useFrame((_, dt) => {
    if (!mesh.current) return
    const p = mesh.current.position
    if (Math.abs(x-p.x) + Math.abs(y-p.y) + Math.abs(z-p.z) < 0.001) return
    const fraction = 1 - Math.exp(-Math.min(dt, 0.06) * 17)
    p.set(p.x + (x-p.x)*fraction, p.y + (y-p.y)*fraction, p.z + (z-p.z)*fraction)
    invalidate()
  })
  return <group ref={mesh}><Assembly parts={parts} /></group>
}

function CameraFit({ onReady, onFailure }: { onReady: () => void; onFailure: () => void }) {
  const { gl, size } = useThree()
  useEffect(() => {
    const canvas = gl.domElement
    canvas.addEventListener("webglcontextlost", onFailure)
    onReady()
    return () => canvas.removeEventListener("webglcontextlost", onFailure)
  }, [gl, onReady, onFailure])
  return <OrthographicCamera makeDefault position={[3.5, 11, 20]}
    near={0.1} far={80} zoom={Math.min(size.width / 24, size.height / 7.7)} />
}

type SceneProps = {
  mechanisms?: Mechanisms
  interpolate: boolean
  measured: boolean
  markers: readonly DrawingMarker[]
  grip: unknown
  arrows: Arrow[]
  observed: Set<Group>
  arm: Point | null
  selected: Group | null
  onSelect: (group: Group) => void
  active: boolean
  onReady: () => void
  onFailure: () => void
}
export default function Scene({ mechanisms, interpolate, measured, markers, arm, grip, arrows, observed, selected, onSelect, active, onReady, onFailure }: SceneProps) {
  return <Canvas dpr={[1, 1.5]} frameloop={active ? "demand" : "never"}
    gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}>
    <CameraFit onReady={onReady} onFailure={onFailure} />
    <hemisphereLight args={["#fff6de", "#61958d", 1.8]} />
    <directionalLight position={[-6, 9, 6]} intensity={2.2} />
    <directionalLight position={[5, 3, -6]} intensity={1.2} color="#c2e6df" />
    <Assembly parts={benchParts} />
    {instruments.map(({ group, label, x, fixed, moving }) => <group key={group}
      onClick={event => { if (event.delta < 4) { event.stopPropagation(); onSelect(group) } }}>
      <Assembly parts={fixed} selected={selected === group} />
      {moving.map(({ kind, parts }) => {
        const offset = mechanismOffset(kind, mechanisms)
        return offset && <MovingAssembly key={kind} parts={parts} offset={offset} animate={interpolate} />
      })}
      <Html center position={[x, 3.65, -0.5]} zIndexRange={[2, 1]} pointerEvents="none">
        <span className={styles.label}>{measured && group === "reader" ? "◆ " : observed.has(group) && "● "}{label}</span>
      </Html>
    </group>)}
    {arrows.map(({ id, from, to }) => {
      const dx = to[0] - from[0]
      return <group key={id} position={[(from[0]+to[0])/2, from[1]+0.12, from[2]+0.48]}>
        <mesh><boxGeometry args={[Math.abs(dx),0.025,0.035]} /><meshBasicMaterial color="#ffb57d" /></mesh>
        <mesh position={[dx/2,0,0]} rotation={[0,0,-Math.sign(dx)*Math.PI/2]}>
          <coneGeometry args={[0.085,0.20,8]} /><meshBasicMaterial color="#ffb57d" />
        </mesh>
      </group>
    })}
    {arm && <group position={arm}><Assembly parts={armForGrip(grip)} />
      {typeof grip === "string" && <Html center position={[0, 0.30, 2.0]} zIndexRange={[2, 1]} pointerEvents="none">
        <span className={styles.gripper}>Gripper · {grip}</span>
      </Html>}
    </group>}
    {markers.filter(marker => marker.kind === "plate").map(({ id, position: [x, y, z] }) =>
      <mesh key={id} position={[x, y + 0.09, z]}>
        <boxGeometry args={[0.87, 0.16, 0.59]} /><meshStandardMaterial color="#f58a48" />
      </mesh>)}
    <OrbitControls target={[0, 0.85, 0]} enabled={active} enableDamping={false}
      enablePan={false} enableZoom={false} minAzimuthAngle={-0.42} maxAzimuthAngle={0.42}
      minPolarAngle={0.62} maxPolarAngle={1.32} />
  </Canvas>
}
