"use client"

import { Canvas, useFrame, useThree } from "@react-three/fiber"
import { OrbitControls } from "@react-three/drei/core/OrbitControls"
import type { OrbitControls as OrbitController } from "three-stdlib"
import type { OrthographicCamera } from "three"
import { memo, useEffect, useLayoutEffect, useMemo, useRef } from "react"
import { CanvasTexture, Group as ObjectGroup, PCFShadowMap, SRGBColorSpace } from "three"
import { buildAssembly } from "./mesh"
import { armForGrip, benchParts, instruments, mechanismOffset, type Mechanisms, type DrawingMarker, type Group, type Part, type Point } from "./geometry"
import { RouteModel } from "./route-model"
import type { RouteSample } from "./transfer-replay"
import type { Arrow } from "./projection"

function StationLabel({ text, position, highlighted, selected }: { text: string; position: Point; highlighted?: boolean; selected?: boolean }) {
  const width = useThree(state => state.size.width)
  const texture = useMemo(() => {
    const canvas = document.createElement("canvas")
    const font = '600 45px ui-monospace, monospace'
    const context = canvas.getContext("2d")!
    context.font = font
    canvas.width = Math.ceil(context.measureText(text).width) + 32
    canvas.height = 72
    context.font = font
    context.textAlign = "center"
    context.textBaseline = "middle"
    context.fillStyle = highlighted ? "#ffd0a5" : "#eef1df"
    context.fillText(text, canvas.width / 2, canvas.height / 2)
    const result = new CanvasTexture(canvas)
    result.colorSpace = SRGBColorSpace
    return result
  }, [text, highlighted])
  useEffect(() => () => texture.dispose(), [texture])
  if (width < 460 && !selected) return null
  return <sprite position={position} scale={[0.38 * texture.image.width / texture.image.height, 0.38, 1]} renderOrder={3}>
    <spriteMaterial map={texture} transparent depthWrite={false} depthTest={false} toneMapped={false}/>
  </sprite>
}

// Batch each rigid assembly into one draw call, including its access ports and vents.
const Assembly = memo(function Assembly({ parts, selected = false }: { parts: Part[]; selected?: boolean }) {
  const geometry = useMemo(() => buildAssembly(parts), [parts])
  useEffect(() => () => geometry.dispose(), [geometry])
  return <mesh geometry={geometry} castShadow receiveShadow>
    <meshStandardMaterial vertexColors roughness={0.47} metalness={0.23}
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

const cameras = { overview: [7.2, 10.1, 21], rail: [0, 5.2, 22], overhead: [0, 21, 3.2] } as const
type CameraProps = {angle:keyof typeof cameras; zoom:number; reset:number; active:boolean; onZoom:(zoom:number)=>void; onReady:()=>void; onFailure:()=>void}
function CameraRig({angle,zoom,reset,active,onZoom,onReady,onFailure}:CameraProps) {
  const {gl,size,invalidate}=useThree()
  const controls=useRef<OrbitController>(null)
  const appliedZoom=useRef<number>(0)
  const fit=Math.min(size.width/23.8,size.height/9)
  useLayoutEffect(()=>{
    const orbit=controls.current
    if(!orbit)return
    const [x,y,z]=cameras[angle]
    orbit.object.position.set(x,y,z)
    orbit.target.set(0,.85,0)
    orbit.update()
    invalidate()
  },[angle,reset,invalidate])
  useLayoutEffect(()=>{
    const orbit=controls.current
    if(!orbit)return
    const lens=orbit.object as OrthographicCamera
    appliedZoom.current=fit*zoom
    lens.zoom=appliedZoom.current
    lens.updateProjectionMatrix()
    if(zoom===1){
      lens.position.sub(orbit.target)
      orbit.target.set(0,.85,0)
      lens.position.add(orbit.target)
      orbit.update()
    }
    invalidate()
  },[fit,zoom,invalidate])
  useEffect(() => {
    const canvas = gl.domElement
    canvas.addEventListener("webglcontextlost", onFailure)
    onReady()
    return () => canvas.removeEventListener("webglcontextlost", onFailure)
  }, [gl, onReady, onFailure])
  return <OrbitControls ref={controls} enabled={active} enableDamping={false}
    minZoom={fit} maxZoom={fit*4} enablePan={zoom>1.001} zoomSpeed={0.85}
    onChange={()=>{
      const lens=controls.current?.object as OrthographicCamera|undefined
      if(!lens || !appliedZoom.current || Math.abs(lens.zoom-appliedZoom.current)<.001)return
      appliedZoom.current=lens.zoom
      onZoom(Math.max(1,Math.min(4,lens.zoom/fit)))
    }}
    minAzimuthAngle={-.72} maxAzimuthAngle={.72} minPolarAngle={.12} maxPolarAngle={1.4}/>
}

type SceneProps = CameraProps & {
  mechanisms?: Mechanisms
  interpolate: boolean
  railStale?: boolean
  measuredRail?: Point
  reconstruction?: RouteSample | null
  measured: boolean
  markers: readonly DrawingMarker[]
  grip: unknown
  arrows: Arrow[]
  observed: Set<Group>
  arm: Point | null
  selected: Group | null
  onSelect: (group: Group) => void
}
export default function Scene({ angle, zoom, reset, onZoom, measuredRail, railStale, reconstruction, mechanisms, interpolate, measured, markers, arm, grip, arrows, observed, selected, onSelect, active, onReady, onFailure }: SceneProps) {
  return <Canvas orthographic shadows={{ type: PCFShadowMap }} dpr={[1, 1.5]} frameloop={active ? "demand" : "never"}
    gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}>
    <CameraRig angle={angle} zoom={zoom} reset={reset} active={active} onZoom={onZoom} onReady={onReady} onFailure={onFailure}/>
    <hemisphereLight args={["#fff9ee", "#b1bfba", 1.48]} />
    <directionalLight castShadow position={[-7, 11, 8]} intensity={2.35} color="#fff4dd"
      shadow-mapSize-width={1024} shadow-mapSize-height={512} shadow-camera-left={-14} shadow-camera-right={14}
      shadow-camera-top={7} shadow-camera-bottom={-7} shadow-normalBias={0.025} />
    <directionalLight position={[5, 3, -6]} intensity={1.2} color="#c2e6df" />
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.33, 0]} receiveShadow>
      <planeGeometry args={[80, 80]}/><shadowMaterial transparent opacity={0.32}/>
    </mesh>
    <gridHelper args={[50, 50, "#315451", "#254443"]} position={[0, -0.34, 0]}/>
    <Assembly parts={benchParts} />
    {instruments.map(({ group, label, x, fixed, moving }) => <group key={group}
      onClick={event => { if (event.delta < 4) { event.stopPropagation(); onSelect(group) } }}>
      <Assembly parts={fixed} selected={selected === group} />
      {moving.map(({ kind, parts }) => {
        const offset = mechanismOffset(kind, mechanisms)
        return offset && <MovingAssembly key={kind} parts={parts} offset={offset} animate={interpolate && !(group === "shaker" && mechanisms?.orbit?.some(Boolean))} />
      })}
      <StationLabel text={(measured && group === "reader" ? "◆ " : observed.has(group) ? "● " : "") + label}
        highlighted={observed.has(group) || measured && group === "reader"} selected={selected === group}
        position={[x, Math.max(...fixed.map(p => p.center[1] + p.size[1] / 2)) + 0.65, -0.5]} />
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
    {measuredRail && <group position={measuredRail}>
      <mesh><boxGeometry args={[1.07,.26,.54]}/><meshStandardMaterial color={railStale ? "#b19c80" : "#91e4c9"} emissive={railStale ? "#4b4438" : "#24756c"} emissiveIntensity={.5}/></mesh>
      <mesh position={[0,.22,0]}><cylinderGeometry args={[.15,.22,.21,18]}/><meshStandardMaterial color="#abead4"/></mesh>
    </group>}
    {reconstruction && <RouteModel sample={reconstruction}/>}
    {arm && <group position={arm}><Assembly parts={armForGrip(grip)} />
      {typeof grip === "string" && <StationLabel text={"Gripper · " + grip} position={[0, 0.30, 2.0]} highlighted/>}
    </group>}
    {markers.filter(marker => marker.kind === "plate").map(({ id, position: [x, y, z] }) =>
      <mesh key={id} position={[x, y + 0.09, z]}>
        <boxGeometry args={[0.87, 0.16, 0.59]} /><meshStandardMaterial color="#f58a48" />
      </mesh>)}
  </Canvas>
}
