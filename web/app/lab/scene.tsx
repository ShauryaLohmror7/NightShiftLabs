"use client"

import { Canvas, useThree } from "@react-three/fiber"
import { OrbitControls } from "@react-three/drei/core/OrbitControls"
import { OrthographicCamera } from "@react-three/drei/core/OrthographicCamera"
import { Html } from "@react-three/drei/web/Html"
import { memo, useEffect, useMemo } from "react"
import { buildAssembly } from "./mesh"
import { armForGrip, benchParts, instruments, type DrawingMarker, type Group, type Part, type Point } from "./geometry"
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
export default function Scene({ markers, arm, grip, arrows, observed, selected, onSelect, active, onReady, onFailure }: SceneProps) {
  return <Canvas dpr={[1, 1.5]} frameloop={active ? "demand" : "never"}
    gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}>
    <CameraFit onReady={onReady} onFailure={onFailure} />
    <hemisphereLight args={["#fff6de", "#61958d", 1.8]} />
    <directionalLight position={[-6, 9, 6]} intensity={2.2} />
    <directionalLight position={[5, 3, -6]} intensity={1.2} color="#c2e6df" />
    <Assembly parts={benchParts} />
    {instruments.map(({ group, label, x, parts }) => <group key={group}
      onClick={event => { if (event.delta < 4) { event.stopPropagation(); onSelect(group) } }}>
      <Assembly parts={parts} selected={selected === group} />
      <Html center position={[x, 3.65, -0.5]} zIndexRange={[2, 1]} pointerEvents="none">
        <span className={styles.label}>{observed.has(group) && "● "}{label}</span>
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
