"use client"

import { Canvas, useThree } from "@react-three/fiber"
import { OrbitControls } from "@react-three/drei/core/OrbitControls"
import { Html } from "@react-three/drei/web/Html"
import { useEffect } from "react"
import { OrthographicCamera } from "@react-three/drei/core/OrthographicCamera"
import { benchParts, finishes, instruments, type DrawingMarker, type Part } from "./geometry"
import styles from "./lab.module.css"

function Solid({ part }: { part: Part }) {
  return <mesh position={part.center} scale={part.size}>
    <boxGeometry />
    <meshLambertMaterial color={finishes[part.finish][0]} />
  </mesh>
}

function CameraFit({ onReady, onFailure }: { onReady: () => void; onFailure: () => void }) {
  const { gl, size } = useThree()
  useEffect(() => {
    const canvas = gl.domElement
    canvas.addEventListener("webglcontextlost", onFailure)
    onReady()
    return () => canvas.removeEventListener("webglcontextlost", onFailure)
  }, [gl, onReady, onFailure])
  return <OrthographicCamera makeDefault position={[4, 10, 20]}
    near={0.1} far={80} zoom={Math.min(size.width / 24, size.height / 8.5)} />
}

type SceneProps = { markers: readonly DrawingMarker[]; active: boolean; onReady: () => void; onFailure: () => void }
export default function Scene({ markers, active, onReady, onFailure }: SceneProps) {
  return <Canvas
    dpr={[1, 1.5]} frameloop={active ? "demand" : "never"}
    gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}>
    <CameraFit onReady={onReady} onFailure={onFailure} />
    <ambientLight intensity={1.35} />
    <directionalLight position={[-5, 9, 6]} intensity={1.75} />
    {benchParts.map((part, i) => <Solid key={i} part={part} />)}
    {instruments.map(({ group, label, x, parts }) => <group key={group}>
      {parts.map((part, i) => <Solid key={i} part={part} />)}
      <Html center position={[x, 3.65, -0.5]} zIndexRange={[2, 1]} pointerEvents="none">
        <span className={styles.label}>{label}</span>
      </Html>
    </group>)}
    {markers.map(({ id, kind, position: [x, y, z] }) =>
      <mesh key={kind + id} position={[x, y + (kind === "plate" ? 0.12 : 0.55), z]}>
        {kind === "plate" ? <boxGeometry args={[0.87, 0.15, 0.59]} /> : <octahedronGeometry args={[0.28]} />}
        <meshLambertMaterial color={kind === "plate" ? "#f7995a" : "#f2df9e"} />
      </mesh>)}
    <OrbitControls target={[0, 0.85, 0]} enabled={active} enableDamping={false}
      enablePan={false} enableZoom={false}
      minAzimuthAngle={-0.42} maxAzimuthAngle={0.42}
      minPolarAngle={0.62} maxPolarAngle={1.32} />
  </Canvas>
}
