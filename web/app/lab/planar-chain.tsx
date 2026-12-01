"use client"

import {Component,useEffect, useMemo, useState, type ReactNode} from "react"
import dynamic from "next/dynamic"
import {fitInventory, planarPose, type Axes, type InventoryScope} from "./planar-fit"
import type {JointSample} from "./joint-reading"
import styles from "./planar-chain.module.css"

const Scene=dynamic(()=>import("./native-pose-scene"),{ssr:false})
class PoseBoundary extends Component<{children:ReactNode},{failed:boolean}> {
  state={failed:false}
  static getDerivedStateFromError(){return {failed:true}}
  render(){return this.state.failed ? <p>3D rendering is unavailable. The plan view shows the same pose.</p> : this.props.children}
}

export function PlanarChain({snapshot, joints, measurement}: {snapshot:unknown; joints:Axes; measurement?:{scope:InventoryScope; stale:boolean}}) {
  const [orbit,setOrbit]=useState(false)
  const scope=measurement?.scope
  const fit=useMemo(()=>fitInventory(snapshot,scope),[snapshot,scope])
  if(!fit) return measurement ? <p>Relative pose unavailable for this run’s device and inventory clock.</p> : null
  const p=planarPose(fit.lengths,joints)
  if(!p.length) return null
  const tip=p[3]
  return <section className={styles.inset} aria-label="Carriage-relative planar joint model">
    <div><small>{measurement ? measurement.stale ? "Last measured angles · stale" : "Measured angles" : "Stored target angles"}</small><h4>Carriage-relative joint model</h4></div>
    {typeof joints.rail==="number" && typeof joints.column==="number" && <button type="button" aria-pressed={orbit} onClick={()=>setOrbit(!orbit)}>{orbit ? "Show plan view" : "Inspect in 3D"}</button>}
    {orbit && typeof joints.rail==="number" && typeof joints.column==="number" ? <div className={styles.poseStage} role="img" aria-label="Rotatable PF400 native-axis model">
      <PoseBoundary><Scene points={p} rail={joints.rail} column={joints.column} gripper={joints.gripper}/></PoseBoundary></div> : <svg viewBox="-850 -820 1700 1640" role="img" aria-label="Three inferred links, local plan view, equal millimetre scales">
      {[-750,-500,-250,0,250,500,750].map(n=><g key={n} className={n===0?styles.axis:styles.grid}>
        <path d={`M${n} -760 V760 M-760 ${n} H760`}/></g>)}
      <polyline points={p.map(pt=>pt.x+","+-pt.y).join(" ")} fill="none" stroke="#f4ac74" strokeWidth="19" strokeLinejoin="round"/>
      {p.map((pt,i)=><circle key={i} cx={pt.x} cy={-pt.y} r={i===3?18:24} fill={i===3?"#ffba86":"#a1dacb"}/>)}
      <text x="-740" y="-680">+Y along rail</text><text x="320" y="730">250 mm grid</text>
    </svg>}
    <p>Model tip · X′ {tip.x.toFixed(1)} mm · Y {tip.y.toFixed(1)} mm</p>
    <details><summary>Model basis</summary><p>The three inferred lengths are {fit.lengths.map(v=>v.toFixed(1)).join(", ")} mm. The largest held-out station Y error across {fit.count} nests was {fit.worst.toFixed(3)} mm. X′ follows the serial-link convention. Tool position in the workcell remains uncalibrated.</p>
      <a href={"/api/workcell/teach-points/"+fit.digest}>Target inventory · {fit.observedAt}</a></details>
  </section>
}

export function MeasuredPlanarChain({sample, stale}: {sample:JointSample;stale:boolean}) {
  const scope=sample.scope
  const path=scope ? "/api/workcell/teach-points?"+new URLSearchParams({at:scope.beforeUtc,device_id:scope.device,service_id:scope.service}) : ""
  const [inventory,setInventory]=useState<{path:string;doc:unknown}>()
  useEffect(()=>{
    if(!path) return
    const c=new AbortController()
    void fetch(path,{signal:c.signal,cache:"no-store"}).then(async response=>{
      if(!response.ok) throw Error()
      const body=await response.json()
      if(!c.signal.aborted) setInventory({path,doc:body.snapshot})
    }).catch(()=>{if(!c.signal.aborted) setInventory({path,doc:null})})
    return ()=>c.abort()
  },[path])
  if(!scope || inventory?.path!==path) return null
  return <PlanarChain snapshot={inventory.doc} joints={sample.axes} measurement={{scope,stale}}/>
}
