"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { api } from "../../src/client/api"
import { request } from "../../src/client/transport"
import type { StreamStatus } from "../../src/client/events"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { applyWorkcellEvent, applyWorkcellTransport, createWorkcell, selectWorkcell, type Workcell } from "../../src/workcell"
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
  if (entry?.event?.kind !== "reader_measurement" && entry?.native?.kind !== "reader_measurement") return undefined
  return [entry.event && `event #${entry.event.sequence}`, entry.native && `controller #${entry.native.sequence}`]
    .filter(Boolean).join(" · ")
}

function Monitor({ frame, entries, now, interpolate, extended }: {
  frame: Frame; entries: readonly Entry[]; now: number; interpolate: boolean; extended: boolean
}) {
  if (extended && !frame.resources) return <><Viewer />
    <p>Position and instrument details require the extended workcell selector.</p><EventList entries={entries} /></>
  return <><Viewer readerMeasurement={measurementLabel(entries.at(-1))} positions={frame} nowMs={now} interpolate={interpolate} />
    <div className={styles.evidence}><ObservationPanel frame={frame} /><EventList entries={entries} /></div>
  </>
}

function Live({ id }: { id: string }) {
  const [state, setState] = useState<Workcell | null>(null)
  const [transport, setTransport] = useState<StreamStatus>("connecting")
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const [events, setEvents] = useState<ExecutionEvent[]>([])
  const [extended, setExtended] = useState(false)
  const [now, setNow] = useState(0)
  useEffect(() => {
    let cancelled = false
    let close: (() => void) | undefined
    api.run(id).then(receipt => {
      if (cancelled) return
      if (receipt.run_id !== id) throw new Error("The run receipt identifies another run.")
      setNow(Date.now())
      setState(createWorkcell(id, receipt.source))
      close = api.events(id, 0, event => {
        if (cancelled) return
        setNow(Date.now())
        setState(previous => previous && applyWorkcellEvent(previous, event))
        if (needsExtendedSelector(event)) setExtended(true)
        setEvents(previous => [...previous.slice(-7), event])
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
    {(error || transport === "invalid") && <p role="alert">{error || "The event stream failed validation."} <button onClick={() => { setError(""); setTransport("connecting"); setState(null); setEvents([]); setExtended(false); setAttempt(n => n + 1) }}>Retry run</button></p>}
    {state ? <Monitor frame={selectWorkcell(state, { nowMs: now })} entries={events.map(canonicalEntry)} extended={extended} now={now} interpolate /> : <Viewer />}
  </>
}

function Playback({ recording }: { recording: Recording }) {
  const { source, run } = recording
  const extended = useMemo(() => recording.events.some(needsExtendedSelector), [recording])
  const { stateAt, indexAt, times, entries, unpairedRows } = useMemo(() => indexRecording(recording), [recording])
  const [index, setIndex] = useState(0)
  const [now, setNow] = useState(times[0] ?? 0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const base = useRef(0)
  const state = useMemo(() => entries.length ? stateAt(index) : createWorkcell(run, source), [entries, stateAt, index, run, source])
  function seek(i: number) { setPlaying(false); setIndex(i); setNow(times[i]) }
  useEffect(() => {
    if (!playing) return
    const start = performance.now()
    const offset = base.current
    let timer: ReturnType<typeof setTimeout>
    function advance() {
      const time = Math.min(times[times.length - 1], offset + (performance.now() - start) * speed)
      const i = indexAt(time)
      setNow(time); setIndex(i)
      if (i === times.length - 1) { setPlaying(false); return }
      // Smooth a newly evidenced move. During quiet intervals update the clock
      // at most once per second, waking at the next recorded event.
      const delay = time - times[i] < 300 ? 32 : 1000
      timer = setTimeout(advance, Math.min(delay, (times[i + 1] - time) / speed))
    }
    timer = setTimeout(advance, 0)
    return () => clearTimeout(timer)
  }, [playing, speed, times, indexAt])
  const recent = entries.slice(Math.max(0, index - 7), index + 1)
  const clock = { nowMs: now, replay: true }
  return <>
    <p className={styles.mode}>Replay · {sourceNames[source]} · {recording.platformId ?? run}{recording.status && " · " + recording.status}</p>
    {entries.length ? <div className={styles.playback}>
      <button disabled={entries.length < 2} onClick={() => {
        base.current = index === entries.length - 1 ? times[0] : now
        setPlaying(!playing)
      }}>{playing ? "Pause" : "Play"}</button>
      <label>Event {index + 1} of {entries.length}
        <input aria-label="Recording event" type="range" min="0" max={entries.length - 1} value={index}
          onChange={event => seek(Number(event.target.value))} /></label>
      <time dateTime={new Date(now).toISOString()}>{new Date(now).toISOString().slice(11, 19)} UTC</time>
      <label>Speed <select value={speed} onChange={event => { base.current = now; setSpeed(Number(event.target.value)) }}>
        {[0.5, 1, 2, 4, 16].map(value => <option key={value} value={value}>{value}×</option>)}
      </select></label>
    </div> : <p>No events in this capture.</p>}
    {unpairedRows.length > 0 && <details>
      <summary>Original controller observations without a replay mapping ({unpairedRows.length})</summary>
      <ol>{unpairedRows.map(row => <li key={row.sequence}>Controller #{row.sequence} · {row.kind} · {row.observed_at}</li>)}</ol>
    </details>}
    {recording.timeline?.length && !recording.events.length ? <>
      <Viewer readerMeasurement={measurementLabel(entries[index])} /><p>Plate and robot positions are unavailable in this controller timeline.</p>
      <EventList entries={recent} />
    </> : <Monitor frame={selectWorkcell(state, clock)} entries={recent} extended={extended} now={now} interpolate={playing} />}
  </>
}

function Capture({ level, id }: { level: string; id: string }) {
  const [recording, setRecording] = useState<Recording>()
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    request("/api/levels/" + encodeURIComponent(level) + "/captures/" + encodeURIComponent(id),
      value => decodeCapture(value, level, id), { signal: controller.signal }).then(data => {
        if (!controller.signal.aborted) setRecording(data)
      }).catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Capture unavailable.") })
    return () => controller.abort()
  }, [level, id, attempt])
  if (recording) return <Playback recording={recording} />
  return <><p className={styles.mode}>Replay · Platform capture · {id}</p>
    {error ? <p role="alert">{error} <button onClick={() => { setError(""); setAttempt(n => n+1) }}>Retry capture</button></p> :
      <p role="status">Loading capture…</p>}<Viewer /></>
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
    {standalone && <div className={styles.sources}>
      <label>Open redacted event file <input type="file" accept=".json,.jsonl,.ndjson,application/json"
        onChange={e => { if (e.target.files?.[0]) void load(e.target.files[0]); e.target.value = "" }} /></label>
      {file || fileError ? <button onClick={() => { setFile(undefined); setFileError("") }}>Close recording</button> :
        standalone && !loading && <button onClick={() => void load()}>Replay local SDK rehearsal</button>}
    </div>}
    {standalone && fileError ? <><p role="alert">{fileError}</p><Viewer /></> :
      standalone && loading ? <><p role="status">Loading recording…</p><Viewer /></> :
      standalone && file ? <Playback key={file.key} recording={file.recording} /> :
      invalid ? <><p role="alert">Select one run, or a capture with its level.</p><Viewer /></> :
      capture && level ? <Capture level={level} id={capture} /> : run ? <Live id={run} /> :
      <><p className={styles.mode}>Station reference</p>
        {experiment && <p role="status">No run selected for experiment {experiment}.</p>}
        <Viewer reference /></>}
  </>
}
