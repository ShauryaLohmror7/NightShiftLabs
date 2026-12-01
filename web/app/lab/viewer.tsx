"use client"

import dynamic from "next/dynamic"
import { Component, useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import type { LabState } from "../../src/client/contracts.generated"
import { project, type DrawingMarker } from "./geometry"
import styles from "./lab.module.css"

const Scene = dynamic(() => import("./scene"), { ssr: false })
const motionQuery = "(prefers-reduced-motion: reduce)"
function subscribeMotion(change: () => void) {
  const media = window.matchMedia(motionQuery)
  media.addEventListener("change", change)
  return () => media.removeEventListener("change", change)
}
const prefersReduced = () => window.matchMedia(motionQuery).matches
const serverMotion = () => false

class SceneBoundary extends Component<{ children: ReactNode; onFailure: () => void }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch() { this.props.onFailure() }
  render() { return this.state.failed ? null : this.props.children }
}

type ViewerProps = {
  diagram: ReactNode
  observation?: { source: LabState["source"]; markers: readonly DrawingMarker[] }
}
const sources = { local_mock: "Local mock", platform: "Platform simulation", replay: "Replay" }
export default function Viewer({ diagram, observation }: ViewerProps) {
  const markers = observation?.markers ?? []
  const [requested, setRequested] = useState(false)
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState(false)
  const [visible, setVisible] = useState(false)
  const frame = useRef<HTMLDivElement>(null)
  const reduced = useSyncExternalStore(subscribeMotion, prefersReduced, serverMotion)
  const show3D = requested && !reduced && !failed

  const enter2D = useCallback(() => {
    setRequested(false)
    setReady(false)
  }, [])
  const onReady = useCallback(() => setReady(true), [])
  const onFailure = useCallback(() => {
    setFailed(true)
    enter2D()
  }, [enter2D])

  useEffect(() => {
    const media = window.matchMedia(motionQuery)
    const update = () => { if (media.matches) enter2D() }
    media.addEventListener("change", update)
    return () => media.removeEventListener("change", update)
  }, [enter2D])
  useEffect(() => {
    let inView = true
    const update = () => setVisible(inView && !document.hidden)
    const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting
      update()
    }) : null
    if (frame.current) observer?.observe(frame.current)
    document.addEventListener("visibilitychange", update)
    update()
    return () => {
      observer?.disconnect()
      document.removeEventListener("visibilitychange", update)
    }
  }, [])

  let caption = "Seen from the PF400 rail, looking toward the instruments."
  if (failed) caption = "3D rendering is unavailable. Showing the 2D schematic."
  else if (reduced) caption = "Reduced motion is enabled. Showing the 2D schematic."
  else if (show3D) caption = ready ? "Drag the 3D bench to rotate the view." : "Loading the 3D bench…"

  return <figure className={styles.figure}>
    <div className={styles.bar}>
      <span>Bench schematic{observation && ` · ${sources[observation.source]}`}</span>
      <div role="group" aria-label="Workcell view" className={styles.switch}>
        <button type="button" aria-pressed={!show3D} onClick={enter2D}>2D</button>
        <button type="button" aria-pressed={show3D} disabled={reduced}
          onClick={() => { setFailed(false); setRequested(true) }}>3D</button>
      </div>
    </div>
    <div className={styles.scroll} role="region" aria-label="Workcell drawing" tabIndex={0} ref={frame}>
      <div className={styles.stage}>
        {(!show3D || !ready) && <>
          {diagram}
          {markers.length > 0 && <svg viewBox="0 0 1080 330" className={styles.markers} aria-label="Observed positions">
            {markers.map(({ id, kind, position }) => {
              const [x, y] = project(position)
              return <g key={kind + id} transform={`translate(${x},${y})`}>
                <title>{kind} · {id}</title>
                {kind === "plate" ? <rect x="-14" y="-6" width="28" height="8" fill="#f7995a" stroke="#432d1f" /> :
                  <path d="M0 -22 l6 6 -6 6 -6 -6 Z" fill="#f2df9e" stroke="#432d1f" />}
              </g>
            })}
          </svg>}
        </>}
        {show3D && <div className={styles.canvas} role="img" aria-label="Three-dimensional schematic of six workcell station groups">
          <SceneBoundary onFailure={onFailure}>
            <Scene markers={markers} active={visible} onReady={onReady} onFailure={onFailure} />
          </SceneBoundary>
        </div>}
      </div>
    </div>
    <figcaption className={styles.caption}><span role="status">{caption}</span><span>Instrument shapes are illustrative.</span></figcaption>
  </figure>
}
