"use client"

import { useState } from "react"
import styles from "./target-profile.module.css"
import {PlanarChain} from "./planar-chain"

export type NativeTarget = { id: string; name: string; station: string | null; kind: string; origin: string | null;
  joints: Partial<Record<"rail" | "column" | "shoulder" | "elbow" | "wrist" | "gripper", number | null>> }

export function TargetProfile({ points, snapshot }: { points: NativeTarget[]; snapshot:unknown }) {
  const [picked, setPicked] = useState("")
  const target = points.find(point => point.id === picked) ?? points.find(point => point.kind === "NEST") ?? points[0]
  if (!target) return null
  const { joints } = target
  const rail = joints.rail
  const inRange = typeof rail === "number" && rail >= -500 && rail <= 500
  return <section className={styles.profile} aria-label="Stored target coordinates">
    <div className={styles.head}><h3>Target coordinates</h3><span>{target.origin ?? "Origin unreported"}</span></div>
    <div className={styles.choices} aria-label="Select a teach point">{points.map(point =>
      <button key={point.id} type="button" aria-pressed={point.id === target.id} onClick={() => setPicked(point.id)}>
        {points.some(p => p !== point && p.kind === point.kind) ? point.name : point.kind}</button>)}</div>
    <div className={styles.body}>
      <div className={styles.rail}>
        <div className={styles.railTitle}><span>Rail target</span><strong>{rail == null ? "Unreported" : rail + " mm"}</strong></div>
        <div aria-hidden="true" className={styles.track}>
          {inRange && <i style={{left: (rail + 500) / 10 + "%"}}/>}
        </div><div className={styles.ticks}><span>−500 mm</span><span>0</span><span>+500 mm</span></div>
        <div className={styles.linear}><span>Column <b>{joints.column == null ? "Unreported" : joints.column + " mm"}</b></span>
          <span>Gripper <b>{joints.gripper == null ? "Unreported" : joints.gripper + " mm"}</b></span></div>
      </div>
      <dl className={styles.angles}>{(["shoulder","elbow","wrist"] as const).map(axis => {
        const angle = joints[axis]
        return <div key={axis}><dt>{axis}</dt><dd>{typeof angle === "number" && <i aria-hidden="true"><em style={{transform: "rotate(" + angle + "deg)"}}/></i>}
          <span>{angle == null ? "Unreported" : angle + "°"}</span></dd></div>
      })}</dl>
    </div>
    <PlanarChain snapshot={snapshot} joints={joints}/>
  </section>
}
