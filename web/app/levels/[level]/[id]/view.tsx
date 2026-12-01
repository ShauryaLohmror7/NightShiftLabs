"use client"
import { useEffect, useState } from "react"
import Link from "next/link"
import type { ExecutionEvent } from "../../../../src/client/contracts.generated"
import { request } from "../../../../src/client/transport"
import { wire } from "../../../../src/client/wire"

type Capture = {
  source: "platform"; platform_run_id: string; run_id: string; plan_version: string;
  status: string; verification: string; events: ExecutionEvent[]; reported_result: Record<string, unknown> | null
}
function decode(value: unknown): Capture {
  if (!value || typeof value !== "object" || !("source" in value) || value.source !== "platform" ||
      !("events" in value) || !Array.isArray(value.events)) throw new Error("Invalid platform recording")
  return { ...value as Capture, events: value.events.map(wire("ExecutionEvent")) }
}

export function CaptureView({ level, id }: { level: string; id: string }) {
  const [capture, setCapture] = useState<Capture>()
  const [error, setError] = useState("")
  const [frame, setFrame] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    request("/api/levels/" + encodeURIComponent(level) + "/captures/" + encodeURIComponent(id), decode,
      { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setCapture(value)
    }).catch(() => { if (!controller.signal.aborted) setError("This platform recording is unavailable or invalid.") })
    return () => controller.abort()
  }, [level, id])
  if (error) return <p role="alert">{error} <Link href="/levels">Return to levels</Link></p>
  if (!capture) return <p role="status">Loading recording…</p>
  const event = capture.events[frame]
  return <><Link href="/levels">All challenge levels</Link><p className="meta">REPLAY · Platform run {capture.platform_run_id}</p>
    <p>Execution <strong>{capture.status}</strong> · Scientific verdict <strong>{capture.verification}</strong> · Plan {capture.plan_version}</p>
    <h2>Recorded events</h2>{event ? <>
      <label htmlFor="sequence">Event {frame + 1} of {capture.events.length} </label>
      <input id="sequence" type="range" min="0" max={capture.events.length - 1} value={frame} onChange={e => setFrame(Number(e.target.value))}/>
      <p><button disabled={frame === 0} onClick={() => setFrame(n => n - 1)}>Previous event</button>{" "}
        <button disabled={frame + 1 === capture.events.length} onClick={() => setFrame(n => n + 1)}>Next event</button></p>
      <p aria-live="polite">{event.timestamp} · {event.kind}</p><pre>{JSON.stringify(event.payload, null, 2)}</pre>
    </> : <p>No events in this export.</p>}
    <h2>Reported result</h2>{capture.reported_result ?
      <pre>{JSON.stringify(capture.reported_result, null, 2)}</pre> : <p>No RESULT was recorded in this export.</p>}
  </>
}
