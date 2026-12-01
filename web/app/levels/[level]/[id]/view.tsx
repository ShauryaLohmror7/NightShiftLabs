"use client"
import { useEffect, useState } from "react"
import Link from "next/link"
import { request } from "../../../../src/client/transport"
import { wire } from "../../../../src/client/wire"
import { CaptureLinks, type Capture } from "../../evidence"
import styles from "../../levels.module.css"

function decode(value: unknown): Capture {
  if (!value || typeof value !== "object" || !("source" in value) || value.source !== "platform" ||
      !("events" in value) || !Array.isArray(value.events) || !("timeline" in value) || !Array.isArray(value.timeline)
      || !("event_window" in value) || !value.event_window)
    throw new Error("Invalid platform recording")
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
      if (value.platform_run_id !== id) throw new Error("Recording ID does not match the selected run")
      if (!controller.signal.aborted) setCapture(value)
    }).catch(() => { if (!controller.signal.aborted) setError("This platform recording is unavailable or invalid.") })
    return () => controller.abort()
  }, [level, id])
  if (error) return <p role="alert">{error} <Link href="/levels">Return to levels</Link></p>
  if (!capture) return <p role="status">Loading recording…</p>
  const records = capture.events.length ? capture.events : capture.timeline
  const event = records[frame]
  const outputs = Object.entries(capture.reported_result ?? {})
    .filter(([, value]) => value === null || typeof value !== "object")
  return <><Link href="/levels">All challenge levels</Link><p className="meta">REPLAY · Platform run {capture.platform_run_id}</p>
    <CaptureLinks level={level} id={capture.platform_run_id}/>
    <dl className={styles.facts}>
      <dt>Platform execution</dt><dd>{capture.status}</dd>
      <dt>Local run ID</dt><dd>{capture.run_id ?? "Unknown"}</dd><dt>Plan version</dt><dd>{capture.plan_version ?? "Unknown"}</dd>
      <dt>Scientific verdict</dt><dd>{capture.verification}</dd>
      <dt>Plan validation</dt><dd>Awaiting validation evidence for this version</dd>
      <dt>Organizer gate</dt><dd>Pending scored-run review</dd>
      <dt>Submission readiness</dt><dd>Pending handover review</dd>
    </dl>
    <h2>Recording times</h2>
    <dl className={styles.facts}>
      <dt>Platform start</dt><dd>{capture.start_time ?? "Unknown"}</dd>
      <dt>Platform end</dt><dd>{capture.end_time ?? "Unknown"}</dd>
      <dt>Full run duration</dt><dd>{capture.duration_s == null ? "Unknown" : capture.duration_s + " s"}</dd>
      <dt>Earliest event</dt><dd>{capture.event_window.earliest_at ?? "Unknown"}</dd>
      <dt>Latest event</dt><dd>{capture.event_window.latest_at ?? "Unknown"}</dd>
      <dt>Time between recorded events</dt><dd>{capture.event_window.span_s === null ? "Unknown" : capture.event_window.span_s + " s"}</dd>
    </dl>
    <h2>Recorded events</h2>{event ? <>
      <label htmlFor="sequence">Event {frame + 1} of {records.length} </label>
      <input id="sequence" type="range" min="0" max={records.length - 1} value={frame} onChange={e => setFrame(Number(e.target.value))}/>
      <p><button disabled={frame === 0} onClick={() => setFrame(n => n - 1)}>Previous event</button>{" "}
        <button disabled={frame + 1 === records.length} onClick={() => setFrame(n => n + 1)}>Next event</button></p>
      <p aria-live="polite"><time>{capture.events[frame]?.timestamp ?? capture.timeline[frame]?.observed_at}</time> · {event.kind}</p>
      <pre>{JSON.stringify(event, null, 2)}</pre>
    </> : <p>No events in this export.</p>}
    {capture.events.length > 0 && capture.timeline.length > 0 && <details>
      <summary>Controller timeline ({capture.timeline.length} entries)</summary>
      <pre>{JSON.stringify(capture.timeline, null, 2)}</pre>
    </details>}
    <h2>Reported result</h2>{capture.reported_result ? <>
      {outputs.length > 0 && <dl className={styles.facts}>
        {outputs.map(([key, value]) => <div key={key} className={styles.output}>
          <dt><code>{key}</code></dt><dd>{JSON.stringify(value)}</dd>
        </div>)}
      </dl>}
      <details open={outputs.length === 0}><summary>{capture.original_result_line ? "Original RESULT line" : "Published RESULT fields"}</summary>
        <pre>{capture.original_result_line ?? JSON.stringify(capture.reported_result, null, 2)}</pre>
      </details></> : <p>No RESULT was recorded in this export.</p>}
  </>
}
