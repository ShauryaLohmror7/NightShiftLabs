"use client"

import { useEffect, useState } from "react"
import { request } from "../../src/client/transport"
import { stations } from "./geometry"
import { TargetProfile, type NativeTarget } from "./target-profile"
import styles from "./lab.module.css"

const axes = [["rail", "Rail (mm)"], ["column", "Column (mm)"], ["shoulder", "Shoulder (°)"],
  ["elbow", "Elbow (°)"], ["wrist", "Wrist (°)"], ["gripper", "Gripper (mm)"]] as const
const order = ["SAFE", "TRANSITION", "APPROACH", "NEST", "HOTEL", "HOTEL_APPROACH"]
type Snapshot = { observed_at: string; device_set: string; team_name: string; source: string; kind: string;
  device: { display_name: string }; snapshot_sha256: string; points: NativeTarget[] }

function snapshot(body: unknown) {
  if (!body || typeof body !== "object" || !("snapshot" in body)) throw Error("Invalid target inventory")
  if (body.snapshot === null) return null
  const doc = body.snapshot as Snapshot
  if (doc.kind !== "pf400.teach_points" || doc.source !== "platform" || !Array.isArray(doc.points) ||
      !Number.isFinite(Date.parse(doc.observed_at)) || !/^[a-f0-9]{64}$/.test(doc.snapshot_sha256)) throw Error("Invalid target inventory")
  return doc
}

export function TeachPoints() {
  const [open, setOpen] = useState(false)
  const [doc, setDoc] = useState<Snapshot | null>()
  const [station, setStation] = useState("IN_1")
  const [error, setError] = useState(false)
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const next = await request("/api/workcell/teach-points", snapshot, { signal: controller.signal })
        if (!controller.signal.aborted) { setDoc(next); setError(false) }
      } catch {
        if (!controller.signal.aborted) setError(true)
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(read, 15_000)
      }
    }
    void read()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [open])
  const counts = new Set(doc?.points.map(p => p.station ?? "custom"))
  const choices = [...stations.map(s => String(s.id)), "custom"].filter(name => counts.has(name))
  const selected = choices.includes(station) ? station : choices[0]
  const points = doc?.points.filter(p => (p.station ?? "custom") === selected).sort((a,b) => order.indexOf(a.kind)-order.indexOf(b.kind))
  return <details className={styles.register} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>PF400 teach points <small>Assigned platform targets</small></summary>
    {error && <p role="alert">Could not refresh the published target inventory.{doc && " Showing the last received snapshot."}</p>}
    {doc ? <>
      <p>{doc.device.display_name} · {doc.team_name} · <time>{doc.observed_at}</time></p>
      <p>{doc.points.length} stored targets across {choices.length} station groups. Select a station to inspect its programmed coordinates.</p>
      {choices.length > 0 && <label>Target station <select value={selected} onChange={event => setStation(event.target.value)}>
        {choices.map(site => <option key={site}>{site}</option>)}</select></label>}
      <TargetProfile key={selected} points={points ?? []} snapshot={doc}/>
      <details><summary>Compare all target coordinates</summary>
      <div className={styles.tableWrap} role="region" aria-label="Assigned joint targets" tabIndex={0}><table>
        <caption>Published PF400 joint targets from the assigned inventory</caption>
        <thead><tr><th>Teach point</th>{axes.map(([key,label]) => <th key={key}>{label}</th>)}</tr></thead>
        <tbody>{points?.map(point => <tr key={point.id}><th scope="row">{point.name}<small> · {point.origin ?? "Origin unreported"}</small></th>
          {axes.map(([axis]) => <td key={axis}>{point.joints[axis] ?? "Unreported"}</td>)}</tr>)}</tbody>
      </table></div></details>
      <a href={"/api/workcell/teach-points/" + doc.snapshot_sha256}>Open this immutable snapshot ↗</a>
    </> : !error && <p>{doc === null ? "Awaiting a published snapshot from the assigned PF400." : "Reading published targets…"}</p>}
  </details>
}
