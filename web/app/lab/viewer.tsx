"use client"

import dynamic from "next/dynamic"
import { Component, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import { samplePosition } from "../../src/workcell"
import Diagram, { ArmDrawing } from "./diagram"
import { carriageAnchor, descriptions, groups, instruments, project, stationAnchor, stations, type DrawingMarker, type Mechanisms, type Group, type Point } from "./geometry"
import { observedInstruments, transferArrows, type Frame } from "./projection"
import {ageLabel, robotDisplay} from "./robot-continuity"
import type {TimedRoute} from "./route-continuity"
import { type JointSample } from "./joint-reading"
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

type ViewerProps = { platformClock?: ReactNode; lastJoint?: JointSample; poseClockMs?: number; measured?: JointSample; shake?: import("./shake-playback").ShakeCue; reconstruction?: TimedRoute | null; readerMeasurement?: string; reference?: boolean; positions?: Frame; nowMs?: number; interpolate?: boolean }
export default function Viewer({ platformClock, measured, lastJoint, poseClockMs, shake, reconstruction, reference = false, readerMeasurement, positions, nowMs = 0, interpolate = false }: ViewerProps) {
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
  const [zoom,setZoom]=useState(1)
  const [reset,setReset]=useState(0)
  const previousZoom=useRef(1)
  const hintId=useId()
  const stepZoom=(factor:number)=>setZoom(z=>Math.max(1,Math.min(4,z*factor)))
  function fit(){
    setZoom(1)
    setAngle("overview")
    setReset(n=>n+1)
  }
  useLayoutEffect(()=>{
    const box=frame.current
    if(box && !show3D){
      const ratio=zoom/previousZoom.current
      box.scrollLeft=(box.scrollLeft+box.clientWidth/2)*ratio-box.clientWidth/2
      box.scrollTop=(box.scrollTop+box.clientHeight/2)*ratio-box.clientHeight/2
    }
    previousZoom.current=zoom
  },[zoom,show3D])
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
  const positionClock = poseClockMs ?? nowMs
  const pose = robotDisplay(positions, positionClock, options.reducedMotion, measured ?? lastJoint, Boolean(measured), reconstruction)
  const railFix = pose.kind === "rail" ? pose.point : null
  const arm = reference ? restPose : pose.kind === "station" ? pose.point : null
  const route = pose.kind === "route" ? pose.route : null
  const routeMarker = route && (!motion && route.reducedSite ? carriageAnchor(route.reducedSite) : route.carriage)
  const routeTip = route && (!motion && route.reducedSite ? stationAnchor(route.reducedSite) : route.tool)
  const historical = pose.kind !== "unknown" && pose.stale
  const age = pose.kind === "unknown" ? "" : ageLabel(pose.time, positionClock)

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
  else if (show3D) caption = ready ? "Drag to orbit · Scroll or pinch to zoom · Right-drag to pan when zoomed." : "Loading the 3D bench…"

  return <>
    <figure className={styles.figure}>
      <div className={styles.bar}>
        <div className={styles.figureTitle}><span className={styles.twinMark} aria-hidden="true">⌬</span>
          <div><small>Digital twin</small><strong>UniteLabs workcell</strong></div></div>
        {platformClock}
        <div role="group" aria-label="Workcell view" className={styles.switch}>
          <button type="button" aria-pressed={!show3D} onClick={() => { setRequested(false); setReady(false) }}>2D</button>
          <button type="button" aria-pressed={show3D} disabled={motion !== true}
            onClick={() => { setFailed(false); setRequested(true) }}>3D</button>
        </div>
      </div>
      <div className={styles.sceneFrame}>
      <div className={styles.scroll} role="region" aria-label="Workcell drawing" aria-describedby={hintId} tabIndex={0} ref={frame}
        onKeyDown={event=>{
          if(event.key==="Escape"){setSelected(null);return}
          if(event.key!=="ArrowLeft" && event.key!=="ArrowRight")return
          event.preventDefault()
          const index=instruments.findIndex(s=>s.group===selected)
          const next=index<0 ? (event.key==="ArrowRight" ? 0 : instruments.length-1) : index+(event.key==="ArrowRight" ? 1 : -1)
          setSelected(instruments[(next+instruments.length)%instruments.length].group)
        }}>
        <div className={styles.stage} style={show3D ? undefined : {width:zoom*100+"%",height:zoom*100+"%"}}>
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
              {railFix && <circle data-pose={historical ? "last-measured" : "measured"} cx={project(railFix)[0]} cy={project(railFix)[1]} r="6" fill={historical ? "#ccb18f" : "#9fe7d2"} stroke="#092621" strokeWidth="2"/>}
              {routeMarker && routeTip && <g opacity={historical ? .65 : 1} data-pose={historical ? "last-reconstructed" : "reconstructed"}>
                <line x1={project(routeMarker)[0]} y1={project(routeMarker)[1]} x2={project(routeTip)[0]} y2={project(routeTip)[1]} stroke="#ffb57d" strokeWidth="3" strokeDasharray="5 3"/>
                <rect x={project(routeMarker)[0]-12} y={project(routeMarker)[1]-5} width="24" height="10" rx="3" fill="#d49e71"/>
                <circle cx={project(routeTip)[0]} cy={project(routeTip)[1]} r="4" fill="#ffd7a7"/></g>}
              {arm && <g opacity={historical ? .65 : 1}><ArmDrawing position={arm} grip={grip} /></g>}
            </svg>
          </>}
          {show3D && <div className={styles.canvas} role="img" aria-label="Three-dimensional schematic of six workcell station groups">
            <SceneBoundary onFailure={onFailure}>
              <Scene zoom={zoom} reset={reset} onZoom={setZoom} measuredRail={railFix ?? undefined} railStale={historical} reconstruction={motion ? route : null} angle={angle} mechanisms={mechanisms} interpolate={interpolate} measured={readerMeasurement !== undefined} markers={markers} arm={arm ?? null} grip={grip} arrows={arrows} observed={observed} selected={selected} onSelect={setSelected}
                active={visible} onReady={onReady} onFailure={onFailure} />
            </SceneBoundary>
          </div>}
        </div>
      </div>
      <div className={styles.poseLegends}>
      {shake && <div className={styles.modelLegend}>BioShake · {shake.rpm} rpm setpoint · schematic orbit · receipt #{shake.sequence}</div>}
      {pose.kind === "rail" && <div className={styles.measuredLegend}><span>{historical ? "Last measured rail · stale" : "Measured rail"} · {pose.sample.axes.rail} mm{!railFix && " · outside schematic"}</span>
        {pose.easing && <small>Visual easing between reported rail values</small>}
        {historical && <small>{age} ago · <time dateTime={pose.sample.utc}>{pose.sample.utc}</time></small>}</div>}
      {pose.kind === "unlocated" && <div className={styles.measuredLegend}>{pose.stale ? "Last pose receipt · stale" : "Pose receipt"} · {pose.named.location}<small>Rail position unreported · {age} ago · {new Date(pose.time).toISOString()}</small></div>}
      {pose.kind === "station" && <div className={styles.measuredLegend}>{historical ? "Last station receipt · stale" : "Station receipt"} · {pose.named.location}
        <small>{age} ago · {new Date(pose.time).toISOString()}</small></div>}
      {route && <div className={styles.modelLegend}>{historical ? "Last reconstructed endpoint · stale" : "Route reconstruction"} · {route.label}
        {historical && <small>{age} ago · {new Date(route.heldAt!).toISOString()}</small>}</div>}
      </div>
      </div>
      <div className={styles.viewTools}>
        <div className={styles.zoomTools} role="group" aria-label="Workcell zoom">
          <button type="button" aria-label="Zoom out" disabled={zoom<=1.001} onClick={()=>stepZoom(1/1.35)}>−</button>
          <output aria-label="Zoom level">{Math.round(zoom*100)}%</output>
          <button type="button" aria-label="Zoom in" disabled={zoom>=3.999} onClick={()=>stepZoom(1.35)}>+</button>
          <button type="button" onClick={fit}>Fit workcell</button>
        </div>
        {show3D && <div className={styles.cameraBar} role="group" aria-label="Camera presets">
          {(["overview", "rail", "overhead"] as const).map(view => <button key={view} type="button" aria-pressed={angle === view}
            onClick={()=>{setAngle(view);setReset(n=>n+1)}}>{view === "overview" ? "Overview" : view === "rail" ? "Rail view" : "Overhead"}</button>)}
        </div>}
      </div>
      <div className={styles.stationInfo} aria-live="polite">
        {selected && <><div><strong>{groups[selected].name}</strong><p>{descriptions[selected]}</p>
          <small>{stations.filter(s=>s.group===selected).map(s=>s.id).join(" · ")}</small></div>
          <button type="button" aria-label="Close station details" onClick={()=>setSelected(null)}>×</button></>}
      </div>
      <figcaption className={styles.caption}><span role="status">{caption}</span><span id={hintId}>Select a station by clicking it or using the left and right arrow keys on the drawing.</span>
        <span>{reference ? "Illustrative instrument shapes and PF400 rest pose." :
          "Schematic shapes and joint pose. Motion between observed locations is visual interpolation."}</span></figcaption>
    </figure>
    {readerMeasurement !== undefined && <p className={styles.key}>◆ Reader measurement · {readerMeasurement}</p>}
    {(observed.size > 0 || arrows.length > 0) && <p className={styles.key}>
      {observed.size > 0 && "● Instrument with a current observation. "}
      {arrows.length > 0 && "→ Observed transfer endpoints. The path is schematic."}
    </p>}
  </>
}
