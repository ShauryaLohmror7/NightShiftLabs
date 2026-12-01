"use client"

import {WorkcellGantt,liveTimingRecord,useObservedTiming,type PlannedTiming,type WorkcellTimingProps} from "../schedule/workcell-gantt"
import {retainedRoute} from "./route-continuity"
import {PlatformClock,type ClockMode} from "./platform-clock"
import {spinIntervals} from "./spin-playback"
import {MidnightReadout} from "./midnight-readout"
import {SpinCycle} from "./spin-cycle"
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { api } from "../../src/client/api"
import { terminalCapture, usePublishedCapture } from "../../src/client/use-published-capture"
import type { StreamStatus } from "../../src/client/events"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { applyWorkcellEvent, applyWorkcellTransport, createWorkcell, selectWorkcell, type Workcell } from "../../src/workcell"
import { reconcileJointFrame } from "./joint-frame"
import { JointReadout } from "./joint-readout"
import { firstJointAfter, jointAt, type JointSample } from "./joint-reading"
import { useLiveJointScope } from "./use-live-joint-scope"
import { useJointSessions } from "./use-joint-sessions"
import { shakeIntervals, shakeCueAt, type ShakeCue } from "./shake-playback"
import { recordedTransfers, type RecordedTransfer, type RouteSample } from "./transfer-replay"
import { canonicalEntry, decodeCapture, readEventFile, indexRecording, sourceNames, type Entry, type Recording } from "./recording"
import Viewer from "./viewer"
import { ObservationPanel } from "./observations"
import { eventLabel, type Frame } from "./projection"
import styles from "./lab.module.css"

function EventList({ entries }: { entries: readonly Entry[] }) {
  const latest = entries.at(-1)
  return <section className={styles.log}><h3>Event timeline</h3>
    {entries.length ? <ol reversed>{entries.slice().reverse().map(({ sequence, timestamp, event, native }) => <li key={sequence}>
      <time dateTime={timestamp}>{new Date(timestamp).toISOString().slice(11, 23)} UTC</time>
      <span><b>{event ? eventLabel(event) : native?.kind}</b>
        {[event?.device_id, event?.action_id, event?.plate_id, event?.payload.operation, native?.status, native?.operation]
          .filter((text): text is string => typeof text === "string").map((text, i) => <small key={i}>{text}</small>)}</span>
      <span>{event && native ? `Event #${event.sequence} · controller #${native.sequence}` : `#${sequence}`}</span>
    </li>)}</ol> : <p>No events received.</p>}
    {latest && <details><summary>Inspect latest event</summary>
      {latest.event && <pre>{JSON.stringify(latest.event, null, 2)}</pre>}
      {latest.native && <pre>{JSON.stringify(latest.native, null, 2)}</pre>}
    </details>}
  </section>
}

const needsExtendedSelector = (event: ExecutionEvent) =>
  /^(workcell\.|instrument\.operation\.|plate\.location\.)/.test(event.kind)

function measurementLabel(entry?: Entry) {
  const kind = entry?.event?.kind ?? entry?.native?.kind
  if (!entry || !kind || !["reader_measurement", "curve.read", "plate.read.observed", "device.read.completed", "measurement.observed"].includes(kind)) return undefined
  return [entry.event && `event #${entry.event.sequence}`, entry.native && `controller #${entry.native.sequence}`]
    .filter(Boolean).join(" · ")
}

function Monitor({ frame, entries, now, interpolate, extended, controls, transportStrip, qcPanel, cyclesPanel, nativeOnly, reconstruction, shake, measured, lastJoint, axisReadout, timing, clockMode, poseClockMs }: {
  frame: Frame; entries: readonly Entry[]; now: number; interpolate: boolean; extended: boolean; controls?: ReactNode; transportStrip?:ReactNode; qcPanel?:ReactNode; cyclesPanel?:ReactNode; nativeOnly?: boolean; shake?: ShakeCue; reconstruction?: RouteSample | null; measured?: JointSample; lastJoint?: JointSample; axisReadout?: ReactNode; timing: WorkcellTimingProps; clockMode: ClockMode; poseClockMs?:number
}) {
  const observed = useObservedTiming(timing)
  const clock = timing.source === "platform" && <PlatformClock items={observed.observed} at={timing.clock} mode={clockMode}/>
  const visibleFrame = useMemo(() => reconcileJointFrame(frame,lastJoint),[frame,lastJoint])
  const hasPositions = !nativeOnly && (!extended || Boolean(frame.resources))
  return <><Viewer platformClock={clock} measured={measured} lastJoint={lastJoint} poseClockMs={poseClockMs} shake={shake} reconstruction={measured ? undefined : reconstruction} readerMeasurement={measurementLabel(entries.at(-1))} positions={hasPositions ? visibleFrame : undefined}
    nowMs={now} interpolate={interpolate} />
    {transportStrip}{qcPanel}<WorkcellGantt {...timing} {...observed}/>{cyclesPanel}{controls}{axisReadout}
    {hasPositions ? <div className={styles.evidence}><ObservationPanel frame={visibleFrame} measured={measured} /><EventList entries={entries} /></div> : <>
      <p>{nativeOnly ? "Plate and robot positions are unavailable in this controller timeline." :
        "Position and instrument details require the extended workcell selector."}</p><EventList entries={entries}/></>}
  </>
}

function Live({ id,experiment }: { id: string;experiment?:string }) {
  const [state, setState] = useState<Workcell | null>(null)
  const [runVersion,setRunVersion]=useState<string>()
  const [platformVersion, setPlatformVersion] = useState<string>()
  const scope = useLiveJointScope(id,platformVersion)
  const jointFeed = useJointSessions(scope, scope?.until === undefined)
  const axes = jointAt(jointFeed?.data?.samples ?? [], jointFeed?.wall ?? NaN, 3000)
  const [transport, setTransport] = useState<StreamStatus>("connecting")
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const [events, setEvents] = useState<ExecutionEvent[]>([])
  const [timing,setTiming]=useState<ExecutionEvent[]>([])
  const declared=timing[0]?.kind==="run.started" ? timing[0].payload.experiment_id : undefined
  const [extended, setExtended] = useState(false)
  const [now, setNow] = useState(0)
  useEffect(() => {
    let cancelled = false
    let close: (() => void) | undefined
    api.run(id).then(receipt => {
      if (cancelled) return
      if (receipt.run_id !== id) throw new Error("The run receipt identifies another run.")
      setRunVersion(receipt.plan_version)
      setPlatformVersion(receipt.source === "platform" ? receipt.plan_version : undefined)
      setNow(Date.now())
      setState(createWorkcell(id, receipt.source))
      close = api.events(id, 0, event => {
        if (cancelled) return
        setNow(Date.now())
        setState(previous => previous && applyWorkcellEvent(previous, event))
        if (needsExtendedSelector(event)) setExtended(true)
        setEvents(previous => [...previous.slice(-7),event])
        const stamp=liveTimingRecord(event)
        if(stamp)setTiming(previous=>[...previous,stamp])
      }, status => {
        if (cancelled) return
        setTransport(status)
        setState(previous => previous && applyWorkcellTransport(previous, status))
      })
    }).catch(reason => { if (!cancelled) setError(reason instanceof Error ? reason.message : "Run unavailable.") })
    return () => { cancelled = true; close?.() }
  }, [id, attempt])
  // Wake only for an observed transition and its expiry, even during SSE silence.
  useEffect(() => {
    if (!state?.snapshot || state.connection !== "connected") return
    const observed = state.snapshot.atMs
    const ageLimit = state.staleAfterMs
    const current: Frame = selectWorkcell(state, { nowMs: Date.now() })
    const markers = [current.robot, ...current.plates]
    const deadlines = [observed, ...markers.flatMap(m => m.lastObserved ? [m.lastObserved.atMs] : []),
      ...(current.resources ?? []).flatMap(f => f.evidence ? [f.evidence.atMs] : []),
      ...(current.activities ?? []).map(a => a.atMs), ...(current.operations ?? []).map(op => op.atMs)].map(time => time + ageLimit)
    const endOfMotion = Math.max(0, ...markers.flatMap(m => m.samples.length > 1 ? [m.samples[m.samples.length-1].atMs + 300] : []))
    let timer: ReturnType<typeof setTimeout>
    function tick() {
      const clock = Date.now()
      setNow(clock)
      const next = Math.min(...deadlines.filter(time => time > clock))
      if (Number.isFinite(next)) timer = setTimeout(tick, Math.min(next - clock, clock < endOfMotion ? 32 : 2**31 - 1))
    }
    timer = setTimeout(tick, 0)
    return () => clearTimeout(timer)
  }, [state])
  return <>
    <p className={styles.mode}>Run stream · {state ? sourceNames[state.source] + " · " : ""}{id} · {transport}</p>
    {(error || transport === "invalid") && <p role="alert">{error || "The event stream failed validation."} <button onClick={() => { setError(""); setTransport("connecting"); setState(null); setEvents([]); setTiming([]); setExtended(false); setAttempt(n => n + 1) }}>Retry run</button></p>}
    {state ? <Monitor poseClockMs={jointFeed?.wall} clockMode="latest" timing={{run:id,source:state.source,version:runVersion,experiment:experiment ?? (typeof declared==="string" ? declared : undefined),
        events:timing,clock:events.length ? Date.parse(events[events.length-1].timestamp) : undefined}} lastJoint={axes.sample} measured={!jointFeed?.failed && axes.current && scope?.until === undefined ? axes.sample : undefined}
      axisReadout={platformVersion && <JointReadout cursor={{ ...axes, current: Boolean(!jointFeed?.failed && axes.current && scope?.until === undefined) }}
        device={jointFeed?.data?.device} unavailable={!scope || Boolean(jointFeed && !jointFeed.data?.samples.length)}
        waiting={Boolean(scope && !jointFeed)} count={jointFeed?.data?.samples.length ?? 0} error={jointFeed?.failed}/>}
      frame={selectWorkcell(state, { nowMs: now })} entries={events.map(canonicalEntry)} extended={extended} now={now} interpolate /> : <Viewer />}
  </>
}

const noSamples: JointSample[] = []

export function Playback({ recording,planned }: { recording: Recording;planned?:PlannedTiming }) {
  const { source, run } = recording
  const extended = useMemo(() => recording.events.some(needsExtendedSelector), [recording])
  const activeCapture = Boolean(recording.platformId && !terminalCapture(recording.status))
  const jointFeed = useJointSessions(recording.jointScope, activeCapture)
  const samples = jointFeed?.data?.samples ?? noSamples
  const indexed = useMemo(() => indexRecording(recording), [recording])
  const { stateAt, indexAt, times, entries, unpairedRows } = indexed
  const playbackEnd = Math.max(times.at(-1) ?? 0, samples.at(-1)?.time ?? 0)
  const cycles=useMemo(()=>spinIntervals(recording.events).sort((a,b)=>a.start-b.start),[recording.events])
  const [selectedCycle,setSelectedCycle]=useState<number|null>()
  const mixes = useMemo(() => shakeIntervals(recording.events),[recording.events])
  const transfers = useMemo(() => recordedTransfers(indexed), [indexed])
  const [chosenTransfer, setChosenTransfer] = useState("")
  const [clipRevision, setClipRevision] = useState(0)
  const [showRoute, setShowRoute] = useState(true)
  const content = useRef<HTMLDivElement>(null)
  const clip = useRef<Pick<RecordedTransfer,"ended"|"finalIndex"> | null>(null)
  function revealWorkcell() {
    const figure = content.current?.querySelector("figure")
    const box = figure?.getBoundingClientRect()
    if (box && (box.top < -8 || box.top > window.innerHeight * .4))
      figure?.scrollIntoView({block:"start",behavior:window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"})
  }
  const transfer = transfers.find(t => t.action === chosenTransfer) ?? transfers[0]
  const [cursor, setCursor] = useState<{ index: number; eventId?: string; controllerSequence?: number; time: number }>()
  const [follow, setFollow] = useState(Boolean(recording.platformId && !terminalCapture(recording.status)))
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const base = useRef(0)
  function matches(entry?: Entry) {
    return !!entry && !!cursor && ((cursor.eventId !== undefined && entry.event?.event_id === cursor.eventId)
      || (cursor.controllerSequence !== undefined && entry.native?.sequence === cursor.controllerSequence))
  }
  const storedIndex = cursor && matches(entries[cursor.index]) ? cursor.index :
    cursor ? Math.max(0, entries.findIndex(matches)) : 0
  const index = follow ? Math.max(0, entries.length - 1) : storedIndex
  const now = follow ? (times[index] ?? 0) : (cursor?.time ?? times[index] ?? 0)
  const joint = jointAt(samples, follow && activeCapture ? jointFeed?.wall ?? NaN : now, 3000)
  const measured = !jointFeed?.failed && joint.current ? joint.sample : undefined
  const state = useMemo(() => entries.length ? stateAt(index) : createWorkcell(run, source), [entries, stateAt, index, run, source])
  function seek(i: number) {
    clip.current = null
    setFollow(false); setPlaying(false)
    setCursor({ index: i, eventId: entries[i]?.event?.event_id, controllerSequence: entries[i]?.native?.sequence, time: times[i] })
  }
  function playTransfer() {
    if (!transfer) return
    revealWorkcell()
    seek(transfer.startIndex)
    clip.current = transfer
    setClipRevision(n => n + 1)
    base.current = transfer.started
    setShowRoute(true)
    setFollow(false)
    setPlaying(true)
  }
  useEffect(() => {
    if (!playing) return
    const start = performance.now()
    const offset = base.current
    let timer: ReturnType<typeof setTimeout>
    function advance() {
      const time = Math.min(playbackEnd, offset + (performance.now() - start) * speed)
      const excerpt = clip.current
      if (excerpt && time >= excerpt.ended) {
        const last = entries[excerpt.finalIndex]
        base.current = times[excerpt.finalIndex]
        setCursor({ index: excerpt.finalIndex, eventId: last.event?.event_id, controllerSequence: last.native?.sequence, time: base.current })
        setPlaying(false)
        clip.current = null
        return
      }
      const i = indexAt(time)
      base.current = time
      setCursor({ index: i, eventId: entries[i].event?.event_id, controllerSequence: entries[i].native?.sequence, time })
      if (time >= playbackEnd) { setPlaying(false); return }
      // Smooth a newly evidenced move. During quiet intervals update the clock
      // at most once per second, waking at the next recorded event.
      const moving = showRoute && transfers.some(move => time >= move.started && time < move.ended)
      const spinning = cycles.some(cycle => time >= cycle.start && time < cycle.end)
      const delay = moving || spinning || shakeCueAt(mixes,time) || time - times[i] < 300 ? 32 : 1000
      const nextSample = samples[firstJointAfter(samples,time)]?.time ?? Infinity
      const next = Math.min(times[i + 1] ?? playbackEnd, nextSample)
      timer = setTimeout(advance, Math.min(delay, Math.max(1,(next - time) / speed)))
    }
    timer = setTimeout(advance, 0)
    return () => clearTimeout(timer)
  }, [playing, speed, times, indexAt, entries, samples, playbackEnd, showRoute, transfers, cycles, clipRevision, mixes])
  const recent = entries.slice(Math.max(0, index - 7), index + 1)
  const clock = { nowMs: now, replay: true }
  const currentTransfer = showRoute && !follow ? transfers.findLast(move => move.started <= now) : undefined
  const preview = currentTransfer ? retainedRoute(currentTransfer,now) : null
  function playAxes() {
    if (!samples.length || !entries.length) return
    const sample = samples[0], i = indexAt(sample.time), entry = entries[i]
    setCursor({ index: i, eventId: entry.event?.event_id, controllerSequence: entry.native?.sequence, time: sample.time })
    setFollow(false); setShowRoute(false); clip.current = null
    base.current = sample.time
    setClipRevision(n => n + 1)
    setPlaying(samples.length > 1)
    revealWorkcell()
  }
  const readout = recording.platformId && <JointReadout cursor={{ ...joint, current: Boolean(measured) }}
    device={jointFeed?.data?.device} unavailable={!recording.jointScope || Boolean(jointFeed && !samples.length)}
    waiting={Boolean(recording.jointScope && !jointFeed)} count={samples.length} error={jointFeed?.failed}/>
  function replayQC() {
    if (!entries.length) return
    seek(0)
    base.current = times[0]
    setSpeed(16)
    setShowRoute(true)
    setClipRevision(n => n + 1)
    setPlaying(entries.length > 1)
  }
  const qcPanel = recording.demo === "midnight-express" && source === "platform" &&
    <MidnightReadout events={recording.events} sequence={entries[index]?.event?.sequence ?? 0}
      run={run} version={recording.events[0]?.plan_version ?? ""} replay={replayQC}/>
  const cyclesPanel = <SpinCycle cycles={cycles} selected={selectedCycle} select={setSelectedCycle} now={now} replay={(start,end)=>{
      seek(indexAt(start))
      clip.current={ended:end, finalIndex:indexAt(end)}
      base.current=start
      setClipRevision(n=>n+1)
      setPlaying(true)
    }}/>
  const transportStrip = <div id="run-playback" className={styles.transport} role="group" aria-label="Run playback">
    {entries.length ? <div className={styles.playback}>
      <button className={styles.playToggle} type="button" data-playing={playing} disabled={entries.length < 2} onClick={() => {
        if (playing) { setPlaying(false); return }
        if (follow) seek(index)
        base.current = index === entries.length - 1 ? times[0] : now
        setPlaying(true)
      }}>{playing ? "Pause" : "Play"}</button>
      <label>Event {index + 1} of {entries.length}
        <input aria-label="Recording event" type="range" min="0" max={entries.length - 1} value={index}
          onChange={event => seek(Number(event.target.value))} /></label>
      <time aria-label="Recorded playhead time" dateTime={new Date(now).toISOString()}>Recorded {new Date(now).toISOString().slice(11, 23)} UTC</time>
      <label>Speed <select value={speed} onChange={event => { base.current = now; setSpeed(Number(event.target.value)) }}>
        {[0.5, 1, 2, 4, 16].map(value => <option key={value} value={value}>{value}×</option>)}
      </select></label>
    </div> : <p>No events in this capture.</p>}
    {recording.platformId && <button className={styles.follow} type="button" aria-pressed={follow} onClick={() => {
      if (follow && entries.length) seek(index)
      else { setPlaying(false); setFollow(!follow) }
    }}>Follow latest observation</button>}
  </div>
  const controls = (samples.length>0 || transfer || mixes.length>0 || unpairedRows.length>0) && <div className={styles.controls}>
    {samples.length > 0 && <button type="button" onClick={playAxes}>Replay measured joints</button>}
    {transfer && <section className={styles.transferClip} aria-label="Recorded robot transfer">
      <div><small>Recorded PF400 transfer</small><strong>{transfer.plate} · {transfer.from} → {transfer.to}</strong></div>
      {transfers.length > 1 && <label>Transfer <select value={transfer.action} onChange={event => {
        setPlaying(false); clip.current = null; setChosenTransfer(event.target.value)
      }}>{transfers.map(t => <option key={t.action} value={t.action}>{t.action} · {t.from} → {t.to}</option>)}</select></label>}
      <button type="button" onClick={playTransfer}>Replay transfer</button>
      <label><input type="checkbox" checked={showRoute} onChange={event => {
        if (follow && event.target.checked) seek(index)
        setShowRoute(event.target.checked)
      }}/> Reconstruct recorded transfers</label>
      <span>{((transfer.ended - transfer.started) / 1000).toFixed(3)} s recorded · schematic motion</span>
      <details><summary>Transfer evidence and timing</summary>
        <p>SDK start #{transfer.startSequence} · <time>{new Date(transfer.started).toISOString()}</time><br/>
          Placement #{transfer.placementSequence} · <time>{new Date(transfer.placed).toISOString()}</time><br/>
          SDK completion #{transfer.endSequence} · <time>{new Date(transfer.ended).toISOString()}</time></p>
        <p>The amber overlay reconstructs the documented SAFE, TRANSITION, APPROACH and NEST order.
          The model starts at the source SAFE waypoint. Intermediate times, jaw motion and tool positions are illustrative. The helper commands 133 mm open and 124 mm grip. Placement and overall duration come from the receipts.</p>
      </details>
      {preview && currentTransfer && !measured && now <= currentTransfer.ended &&
        <output>Reconstructed {preview.label} · {((now-currentTransfer.started)/1000).toFixed(2)} s elapsed</output>}
    </section>}
    {mixes.length>0 && <details><summary>Recorded mixing operations ({mixes.length})</summary>
      {mixes.map(m=><p key={m.sequence}><button type="button" onClick={()=>{
        revealWorkcell()
        seek(indexAt(m.start))
        clip.current={ended:m.end,finalIndex:indexAt(m.end)}
        base.current=m.start
        setClipRevision(n=>n+1)
        setPlaying(true)
      }}>Replay BioShake mix</button> {m.rpm} rpm setpoint · {((m.end-m.start)/1000).toFixed(3)} s · receipt #{m.sequence}</p>)}
      <p>The shaded platform shows a schematic orbit during the acknowledged command interval. The receipt gives the speed setpoint and clock times.</p>
    </details>}
    {unpairedRows.length > 0 && <details>
      <summary>Original controller observations without a replay mapping ({unpairedRows.length})</summary>
      <ol>{unpairedRows.map(row => <li key={row.sequence}>Controller #{row.sequence} · {row.kind} · {row.observed_at}</li>)}</ol>
    </details>}
  </div>
  return <div ref={content} className={styles.recording}>
    <div className={styles.replayHeader}>
      <p className={styles.mode}>Replay · {sourceNames[source]} · {recording.platformId ?? run}{recording.status && " · " + recording.status}</p>
      <nav aria-label="Replay shortcuts">
        <a href="#run-playback">Playback ↓</a>
        {cycles.length > 0 && <a href="#centrifuge-cycles">Centrifuge cycles ({cycles.length}) ↓</a>}
      </nav>
    </div>
    <Monitor poseClockMs={follow && activeCapture ? jointFeed?.wall : now} clockMode={follow && activeCapture ? "latest" : playing ? "playing" : "paused"}
      transportStrip={transportStrip} qcPanel={qcPanel} cyclesPanel={cyclesPanel}
      timing={{onObservedSelect:item=>{
        const cycle=cycles.find(c=>c.device===item.lane && c.startSequence===item.start.sequence && c.endSequence===item.end?.sequence)
        if(cycle)setSelectedCycle(cycle.startSequence)
      },run,source,version:recording.events[0]?.plan_version,events:recording.events,native:recording.timeline,start_time:recording.start_time,
        end_time:recording.end_time,clock:entries.length ? now : undefined,planned}} lastJoint={joint.sample} measured={measured} axisReadout={readout} shake={follow ? undefined : shakeCueAt(mixes,now)} reconstruction={preview} controls={controls} frame={selectWorkcell(state, clock)} entries={recent} extended={extended}
      nativeOnly={Boolean(recording.timeline?.length && !recording.events.length)} now={now} interpolate={playing} />
  </div>
}

function Capture({ level, id }: { level: string; id: string }) {
  const { capture, error, checked, refresh } = usePublishedCapture(level, id, decodeCapture)
  const observation = capture?.timeline?.at(-1)?.observed_at
  return <>
    {error && <p role="alert">{capture && "Showing the last successful export. "}{error} <button onClick={refresh}>Retry capture</button></p>}
    {capture ? <Playback recording={capture}/> : <>
      {!error && <p role="status">Loading capture…</p>}<Viewer/>
    </>}
    {capture && <div className={styles.feed}>
      <span>{terminalCapture(capture.status) ? "Published terminal capture" : "Checking published capture every 10 s"}</span>
      {observation && <span>Last controller observation <time dateTime={observation}>{new Date(observation).toISOString().slice(11, 19)} UTC</time></span>}
      {checked && <span>Last successful check <time dateTime={checked}>{checked.slice(11, 19)} UTC</time></span>}
      {!error && <button onClick={refresh}>Refresh capture</button>}
    </div>}
  </>
}

export default function MissionControl({ run, capture, level, experiment, invalid }: {
  run?: string; capture?: string; level?: string; experiment?: string; invalid: boolean
}) {
  const [file, setFile] = useState<{ recording: Recording; key: number }>()
  const [fileError, setFileError] = useState("")
  const [loading, setLoading] = useState(false)
  const requestId = useRef(0)
  const standalone = !experiment && !run && !capture && !level && !invalid
  async function load(input?: File) {
    const id = ++requestId.current
    setLoading(true); setFileError(""); setFile(undefined)
    try {
      let sourceFile = input
      if (!sourceFile) {
        const response = await fetch("/replays/local-sdk-transfer.json", { redirect: "error", credentials: "same-origin" })
        if (!response.ok) throw new Error("The local SDK recording is unavailable.")
        sourceFile = new File([await response.blob()], "local-sdk-transfer.json")
      }
      const recording = await readEventFile(sourceFile)
      if (!input && recording.source !== "local_mock") throw new Error("The SDK rehearsal has inconsistent provenance.")
      if (id === requestId.current) setFile({ recording, key: id })
    } catch (reason) {
      if (id === requestId.current) setFileError(reason instanceof Error ? reason.message : "Invalid event file.")
    } finally { if (id === requestId.current) setLoading(false) }
  }
  return <>
    {standalone && fileError ? <><p role="alert">{fileError}</p><Viewer /></> :
      standalone && loading ? <><p role="status">Loading recording…</p><Viewer /></> :
      standalone && file ? <Playback key={file.key} recording={file.recording} /> :
      invalid ? <><p role="alert">Select one run, or a capture with its level.</p><Viewer /></> :
      capture && level ? <Capture key={level + ":" + capture} level={level} id={capture} /> : run ? <Live id={run} experiment={experiment} /> :
      <><p className={styles.mode}>Station reference</p>
        {experiment && <p role="status">No run selected for experiment {experiment}.</p>}
        <Viewer reference /><section className={styles.mode} aria-label="Workcell Gantt"><h2>Workcell Gantt</h2>
          <p>Choose a run or recording to inspect its device lanes and timing evidence.</p></section></>}
    {standalone && <details className={styles.sources}><summary>Recording tools</summary><div>
      <label>Open redacted event file <input type="file" accept=".json,.jsonl,.ndjson,application/json"
        onChange={e => { if (e.target.files?.[0]) void load(e.target.files[0]); e.target.value = "" }} /></label>
      {file || fileError ? <button onClick={() => { setFile(undefined); setFileError("") }}>Close recording</button> :
        standalone && !loading && <button onClick={() => void load()}>Replay local SDK rehearsal</button>}
    </div></details>}
  </>
}
