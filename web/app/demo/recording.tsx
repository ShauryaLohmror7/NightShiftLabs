"use client"
import { useRef, useState } from "react"
import { readRecording } from "../../src/client/replay"
import { wire } from "../../src/client/wire"
import type { ExecutionEvent } from "../../src/client/contracts.generated"

export function Recording() {
  const [events, setEvents] = useState<ExecutionEvent[]>([])
  const [index, setIndex] = useState(0)
  const [error, setError] = useState("")
  const latest = useRef(0)
  const event = events[index]

  async function load(file?: File) {
    if (!file) return
    const loadId = ++latest.current
    setError("")
    try {
      const loaded = await readRecording(file, wire("ExecutionEvent"))
      if (latest.current === loadId) { setEvents(loaded); setIndex(0) }
    } catch (reason) {
      if (latest.current === loadId) {
        setEvents([]); setIndex(0); setError(reason instanceof Error ? reason.message : "Could not read the recording.")
      }
    }
  }

  return <section aria-labelledby="recording-title"><h2 id="recording-title">Replay a recording</h2>
    <p>Open a redacted JSON or JSONL event recording. Playback stays in this tab.</p>
    <label htmlFor="recording-file">Event file </label><input id="recording-file" type="file" accept=".json,.jsonl,application/json"
      onChange={e => { void load(e.target.files?.[0]); e.target.value = "" }}/>
    {error && <p role="alert">{error}</p>}
    {event && <article aria-label="Recorded event"><p className="meta">REPLAY · {event.run_id}</p>
      <p>Recorded source <strong>{event.source}</strong> · Plan {event.plan_version}</p>
      {events[0].sequence > 1 && <p>Partial recording beginning at sequence {events[0].sequence}.</p>}
      <label htmlFor="frame">Event {index + 1} of {events.length} </label>
      <input id="frame" type="range" min="0" max={events.length - 1} value={index} onChange={e => setIndex(Number(e.target.value))}/>
      <div><button disabled={index === 0} onClick={() => setIndex(i => i - 1)}>Previous event</button>{" "}
        <button disabled={index + 1 === events.length} onClick={() => setIndex(i => i + 1)}>Next event</button></div>
      <p aria-live="polite"><strong>{event.kind}</strong> · Sequence {event.sequence} · <time>{event.timestamp}</time></p>
      <pre>{JSON.stringify(event, null, 2)}</pre>
    </article>}
  </section>
}
