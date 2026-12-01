"use client"

import { Canvas, useThree } from "@react-three/fiber"
import { OrbitControls } from "@react-three/drei/core/OrbitControls"
import { OrthographicCamera } from "@react-three/drei/core/OrthographicCamera"
import type { ReactNode } from "react"

type XY = { x:number; y:number }
type Model = { points:readonly XY[]; rail:number; column:number; gripper?:number|null }
type Vec = [number,number,number]

function Box({ position, size, color, children }: {position:Vec;size:Vec;color:string;children?:ReactNode}) {
  return <mesh position={position} castShadow receiveShadow><boxGeometry args={size}/>
    <meshStandardMaterial color={color} metalness={.24} roughness={.48}/>{children}</mesh>
}

function Bearing({ x, z, y, radius }: {x:number;z:number;y:number;radius:number}) {
  return <group position={[x,y,z]}>
    <mesh castShadow><cylinderGeometry args={[radius,radius,.27,32]}/><meshStandardMaterial color="#526f70" metalness={.4} roughness={.42}/></mesh>
    <mesh position={[0,.15,0]}><cylinderGeometry args={[radius*.8,radius*.8,.06,32]}/><meshStandardMaterial color="#e99463"/></mesh>
  </group>
}

function Link({ from,to,y,width,color }: {from:Vec;to:Vec;y:number;width:number;color:string}) {
  const dx=to[0]-from[0], dz=to[2]-from[2]
  return <group position={[(from[0]+to[0])/2,y,(from[2]+to[2])/2]} rotation={[0,Math.atan2(dx,dz),0]}>
    <Box position={[0,0,0]} size={[width,.25,Math.hypot(dx,dz)]} color={color}/>
    <Box position={[0,.14,0]} size={[width*.55,.035,Math.hypot(dx,dz)*.74]} color="#899b9a"/>
  </group>
}

function Pose({points,rail,column,gripper}:Model) {
  // Native +Y follows the rail and native +X points towards the stations. One drawing unit is 100 mm.
  const at: Vec[] = points.map(p=>[-(rail+p.y)/100,column/100+.62,-p.x/100])
  const [base,elbow,wrist,tip] = at
  const heading = Math.atan2(tip[0]-wrist[0],tip[2]-wrist[2])
  return <>
    <Box position={[0,.01,0]} size={[10.8,.24,.92]} color="#3a5556"/>
    {[-.35,.35].map(z=><Box key={z} position={[0,.19,z]} size={[10.1,.10,.10]} color="#adc4b7"/>)}
    {Array.from({length:11},(_,i)=><Box key={i} position={[i-5,.145,.43]} size={[.025,.016,.12]} color="#f4b184"/>)}
    <Box position={[base[0],.35,0]} size={[1.18,.27,1.04]} color="#698981"/>
    <Box position={[base[0],4.15,0]} size={[.56,7.36,.62]} color="#d5ddcf"/>
    <Box position={[base[0],4.15,.33]} size={[.20,7.27,.055]} color="#617c79"/>
    <Bearing x={base[0]} y={base[1]+.28} z={base[2]} radius={.39}/>
    <Link from={base} to={elbow} y={base[1]+.30} width={.42} color="#d9e3d6"/>
    <Bearing x={elbow[0]} y={elbow[1]+.17} z={elbow[2]} radius={.30}/>
    <Link from={elbow} to={wrist} y={wrist[1]+.03} width={.34} color="#c5d6cd"/>
    <Bearing x={wrist[0]} y={wrist[1]+.04} z={wrist[2]} radius={.23}/>
    <Link from={wrist} to={tip} y={tip[1]-.12} width={.18} color="#89a69c"/>
    {gripper != null && Number.isFinite(gripper) && <group position={[tip[0],tip[1]-.25,tip[2]]} rotation={[0,heading,0]}>
      <Box position={[0,0,0]} size={[gripper/100+.10,.12,.19]} color="#5e7774"/>
      {[-1,1].map(side=><Box key={side} position={[side*(gripper/200+.025),-.12,0]} size={[.05,.25,.19]} color="#f2a375"/>)}
    </group>}
  </>
}

function Camera() {
  const {width,height}=useThree(s=>s.size)
  return <>
    <OrthographicCamera makeDefault position={[9,10,19]} near={.05} far={160} zoom={Math.min(width/19,height/12)}/>
    <OrbitControls makeDefault target={[0,2.85,-1.85]} enablePan={false} minZoom={7} maxZoom={140}
      enableDamping={false} minPolarAngle={.06} maxPolarAngle={Math.PI/2-.025}/>
  </>
}

export default function NativePoseScene(props:Model) {
  if (props.points.length!==4 || !props.points.every(p=>Number.isFinite(p.x) && Number.isFinite(p.y)) ||
      !Number.isFinite(props.rail) || !Number.isFinite(props.column)) return null
  return <Canvas frameloop="demand" dpr={[1,1.5]} gl={{antialias:true,alpha:false,powerPreference:"low-power"}}>
    <color attach="background" args={["#112e32"]}/><Camera/>
    <hemisphereLight args={["#fcf5dd","#65817c",1.65]}/>
    <directionalLight position={[-6,13,7]} intensity={2.2} color="#fff4dd"/>
    <directionalLight position={[8,6,-6]} intensity={1.5} color="#8ac4bc"/>
    <gridHelper args={[24,24,"#547a72","#28484a"]} position={[0,-.17,-2]}/>
    <Pose {...props}/>
  </Canvas>
}
