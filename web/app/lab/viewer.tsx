"use client"

import dynamic from "next/dynamic"
import { Component, useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import { samplePosition } from "../../src/workcell"
import Diagram, { ArmDrawing } from "./diagram"
import { carriageAnchor, descriptions, groups, instruments, project, stationAnchor, stations, type DrawingMarker, type Mechanisms, type Group, type Point } from "./geometry"
import { observedInstruments, transferArrows, type Frame } from "./projection"
import { measuredCarriage, type JointSample } from "./joint-reading"
import type { RouteSample } from "./transfer-replay"
import styles from "./lab.module.css"

const Scene = dynamic(() => import("./scene"), { ssr: false })
const motionQuery = "(prefers-reduced-motion: reduce)"
function subscribeMotion(change: () => void) {
  const media = window.matchMedia(motionQuery)
  media.addEventListener("change", change)
  return () => media.removeEventListener("change", change)
}
const allowsMotion = () => !window.matchMedia(motionQuery).matches
const serverMotion = (): boolean | null => null
const restPose: Point = [0, 0.16, 1.7]

class SceneBoundary extends Component<{ children: ReactNode; onFailure: () => void }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch() { this.props.onFailure() }
  render() { return this.state.failed ? null : this.props.children }
}

type ViewerProps = { measured?: JointSample; shake?: import("./shake-playback").ShakeCue; reconstruction?: RouteSample | null; readerMeasurement?: string; reference?: boolean; positions?: Frame; nowMs?: number; interpolate?: boolean }
export default function Viewer({ measured, shake, reconstruction, reference = false, readerMeasurement, positions, nowMs = 0, interpolate = false }: ViewerProps) {
  const [requested, setRequested] = useState(true)
  const [angle, setAngle] = useState<"overview" | "rail" | "overhead">("overview")
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState(false)
  const [visible, setVisible] = useState(false)
  const [selected, setSelected] = useState<Group | null>(null)
  const frame = useRef<HTMLDivElement>(null)
  const motion = useSyncExternalStore(subscribeMotion, allowsMotion, serverMotion)
  const show3D = requested && motion === true && !failed
  const onReady = useCallback(() => setReady(true), [])
  const onFailure = useCallback(() => { setFailed(true); setReady(false) }, [])
  const options = { reducedMotion: !motion || !interpolate }
  const readings = positions?.resources ?? []
  const observedValue = (key: string) => readings.find(field => field.key === key && field.status === "observed")?.value
  const carrier = observedValue("reader.carrier"), clamp = observedValue("bioshake.clamp")
  // Orbital radius and angular phase are schematic. The archived command supplies rpm.
  const orbit: Point = shake && motion && interpolate ? [0.045*Math.cos(shake.phase),0,0.045*Math.sin(shake.phase)] : [0,0,0]
  const mechanisms: Mechanisms | undefined = reference ? undefined : {
    orbit,
    carrier: carrier === "extended" || carrier === "retracted" ? carrier : undefined,
    clamp: clamp === "secured" || clamp === "released" ? clamp : undefined,
  }
  const markers: DrawingMarker[] = []
  for (const plate of positions?.plates ?? []) {
    const position = samplePosition(plate, stationAnchor, nowMs, options)
    if (plate.location === "READER" && carrier === "retracted") continue // Inside the instrument.
    if (position) markers.push({ id: plate.id, kind: "plate", position: plate.location === "BIOSHAKE"
      ? [position[0]+orbit[0],position[1],position[2]+orbit[2]] : position })
  }
  const arrows = transferArrows(positions)
  const observed = observedInstruments(positions)
  const width = positions?.resources?.find(field => field.key === "robot.gripper_width_mm" && field.status === "observed")
  const grip = width?.value ?? (positions?.gripper?.status === "observed" ? positions.gripper.value : null)
  const railFix = measured && measuredCarriage(measured)
  const arm = measured ? null : reference ? restPose : positions && samplePosition(positions.robot, carriageAnchor, nowMs, options)

  useEffect(() => {
    let inView = !("IntersectionObserver" in window)
    const update = () => setVisible(inView && !document.hidden)
    const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting
      update()
    }) : null
    if (frame.current) observer?.observe(frame.current)
    document.addEventListener("visibilitychange", update)
    update()
    return () => { observer?.disconnect(); document.removeEventListener("visibilitychange", update) }
  }, [])

  let caption = "Seen from the PF400 rail, looking toward the instruments."
  if (failed) caption = "3D rendering is unavailable. Showing the 2D schematic."
  else if (motion === false) caption = "Reduced motion is enabled. Showing the 2D schematic."
  else if (show3D) caption = ready ? "Drag the 3D bench to rotate the view." : "Loading the 3D bench…"

  return <>
    <figure className={styles.figure}>
      <div className={styles.bar}>
        <div className={styles.figureTitle}><span className={styles.twinMark} aria-hidden="true">⌬</span>
          <div><small>Digital twin</small><strong>UniteLabs workcell</strong></div></div>
        <div role="group" aria-label="Workcell view" className={styles.switch}>
          <button type="button" aria-pressed={!show3D} onClick={() => { setRequested(false); setReady(false) }}>2D</button>
          <button type="button" aria-pressed={show3D} disabled={motion !== true}
            onClick={() => { setFailed(false); setRequested(true) }}>3D</button>
        </div>
      </div>
      <div className={styles.scroll} role="region" aria-label="Workcell drawing" tabIndex={0} ref={frame}>
        <div className={styles.stage}>
          {(!show3D || !ready) && <>
            <Diagram mechanisms={mechanisms} measured={readerMeasurement !== undefined} observed={observed} selected={selected} onSelect={setSelected} />
            <svg viewBox="0 0 1080 330" className={styles.markers} aria-hidden="true">
              <defs><marker id="transfer-tip" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto">
                <path d="M0 0 L6 3 L0 6" fill="none" stroke="#ffb57d" /></marker></defs>
              {arrows.map(arrow => {
                const [sx,sy] = project(arrow.from), [ex,ey] = project(arrow.to)
                return <path key={arrow.id} d={`M${sx} ${sy+12} L${ex} ${ey+12}`} stroke="#ffb57d"
                  strokeWidth="2" strokeDasharray="4 3" markerEnd="url(#transfer-tip)" />
              })}
              {markers.map(({ id, position }) => {
                const [x,y] = project(position)
                return <rect key={id} x={x-16} y={y-5} width="32" height="8" fill="#f7995a" stroke="#432d1f" />
              })}
              {railFix && <circle cx={project(railFix)[0]} cy={project(railFix)[1]} r="6" fill="#9fe7d2" stroke="#092621" strokeWidth="2"/>}
              {arm && <ArmDrawing position={arm} grip={grip} />}
            </svg>
          </>}
          {show3D && <div className={styles.canvas} role="img" aria-label="Three-dimensional schematic of six workcell station groups">
            <SceneBoundary onFailure={onFailure}>
              <Scene measuredRail={railFix ?? undefined} reconstruction={motion ? reconstruction : null} angle={angle} mechanisms={mechanisms} interpolate={interpolate} measured={readerMeasurement !== undefined} markers={markers} arm={arm ?? null} grip={grip} arrows={arrows} observed={observed} selected={selected} onSelect={setSelected}
                active={visible} onReady={onReady} onFailure={onFailure} />
            </SceneBoundary>
          </div>}
        </div>
      </div>
      {shake && <div className={styles.modelLegend}>BioShake · {shake.rpm} rpm setpoint · schematic orbit · receipt #{shake.sequence}</div>}
      {measured && <div className={styles.measuredLegend}>Measured rail · {measured.axes.rail} mm{!railFix && " · outside schematic"}</div>}
      {reconstruction && <div className={styles.modelLegend}>Route reconstruction · {reconstruction.label}</div>}
      {show3D && <div className={styles.cameraBar} role="group" aria-label="Camera presets">
        {(["overview", "rail", "overhead"] as const).map(view => <button key={view} type="button" aria-pressed={angle === view}
          onClick={() => { setSelected(null); setAngle(view) }}>{view === "overview" ? "Overview" : view === "rail" ? "Rail view" : "Overhead"}</button>)}
      </div>}
      <figcaption className={styles.caption}><span role="status">{caption}</span>
        <span>{reference ? "Illustrative instrument shapes and PF400 rest pose." :
          "Schematic shapes and joint pose. Motion between observed locations is visual interpolation."}</span></figcaption>
    </figure>
    {readerMeasurement !== undefined && <p className={styles.key}>◆ Reader measurement · {readerMeasurement}</p>}
    {(observed.size > 0 || arrows.length > 0) && <p className={styles.key}>
      {observed.size > 0 && "● Instrument with a current observation. "}
      {arrows.length > 0 && "→ Observed transfer endpoints. The path is schematic."}
    </p>}
    <div className={styles.details}>
      <label>Inspect station <select value={selected ?? ""} onChange={e => setSelected(e.target.value as Group || null)}>
        <option value="">Choose a station</option>
        {instruments.map(({ group, name }) => <option key={group} value={group}>{name}</option>)}
      </select></label>
      {selected && <div aria-live="polite"><strong>{groups[selected].name}</strong> · {descriptions[selected]}
        <small>{stations.filter(s => s.group === selected).map(s => s.id).join(" · ")}</small></div>}
    </div>
  </>
}
