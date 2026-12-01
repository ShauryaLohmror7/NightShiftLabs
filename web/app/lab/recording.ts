import { jointIdentity, type JointIdentity } from "./joint-sessions"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { wire } from "../../src/client/wire"
import { applyWorkcellEvent, createWorkcell, type Workcell } from "../../src/workcell"

type NativeRow = Record<string, unknown> & { sequence: number; kind: string; observed_at: string }
export type Entry = { sequence: number; timestamp: string; event?: ExecutionEvent; native?: NativeRow }
export const canonicalEntry = (event: ExecutionEvent): Entry => ({ sequence: event.sequence, timestamp: event.timestamp, event })

export type Recording = {
  demo?:"midnight-express"; start_time?: string; end_time?: string
  run: string; source: ExecutionEvent["source"]; events: readonly ExecutionEvent[]; status?: string; timeline?: NativeRow[]; platformId?: string; jointScope?: JointIdentity
}
export const sourceNames = { local_mock: "Local mock", platform: "Platform simulation", replay: "Replay" }

function validateOrder(events: readonly ExecutionEvent[], source: ExecutionEvent["source"], run: string) {
  const ids = new Set<string>()
  let previous = 0
  for (const event of events) {
    if (event.source !== source || event.run_id !== run || event.sequence <= previous || ids.has(event.event_id)) {
      throw new Error("Recording events must have one run and source, unique IDs and increasing sequence numbers.")
    }
    previous = event.sequence
    ids.add(event.event_id)
  }
}

export function fileRecording(events: ExecutionEvent[]): Recording {
  const first = events[0]
  if (!first) throw new Error("The event file is empty.")
  validateOrder(events, first.source, first.run_id)
  return { run: first.run_id, source: first.source, events }
}

// The shared live/recording client requires contiguous events. A redacted
// capture may have sequence gaps, so playback validates order independently.
export async function readEventFile(file: File): Promise<Recording> {
  if (file.size > 8 * 1024 * 1024) throw new Error("Choose a recording smaller than 8 MiB.")
  const text = (await file.text()).trim()
  if (!text) throw new Error("The event file is empty.")
  let rows: unknown
  try {
    rows = text.startsWith("[") ? JSON.parse(text) : text.split(/\r?\n/).map(line => JSON.parse(line))
  } catch {
    throw new Error("Choose a JSON event array or one event per line.")
  }
  if (!Array.isArray(rows)) throw new Error("Expected a list of recorded events.")
  return fileRecording(rows.map(wire("ExecutionEvent")))
}

export function decodeCapture(value: unknown, level: string, id: string): Recording {
  if (!value || typeof value!=="object" || !("level" in value) || String(value.level)!==level) throw Error("The challenge level differs.")
  return decodePlatformBody(value,id)
}

export function decodeMidnightRecording(value:unknown, id:string, experiment:string, version:string):Recording {
  if(!value || typeof value!=="object" || "level" in value || !("demo" in value) || value.demo!=="midnight-express" ||
     !("experiment_id" in value) || value.experiment_id!==experiment || !("plan_version" in value) || value.plan_version!==version ||
     !("workflow_slug" in value) || value.workflow_slug!=="w90-midnight-express") throw Error("Custom recording identity mismatch.")
  return {...decodePlatformBody(value,id),demo:"midnight-express"}
}

function decodePlatformBody(value:unknown, id:string):Recording {
  if (!value || typeof value !== "object" || !("platform_run_id" in value) || value.platform_run_id !== id ||
      !("source" in value) || value.source !== "platform" ||
      !("status" in value) || typeof value.status !== "string" ||
      !("events" in value) || !Array.isArray(value.events)) throw new Error("The capture identity is invalid.")
  const events = value.events.map(wire("ExecutionEvent"))
  const localRun = "run_id" in value ? value.run_id : null
  const plan = "plan_version" in value ? value.plan_version : null
  const run = localRun ?? events[0]?.run_id ?? id
  const version = plan ?? events[0]?.plan_version
  if (typeof run !== "string" || !run.trim()) throw new Error("The capture has an invalid run ID.")
  validateOrder(events, "platform", run)
  if (events.some(event => event.plan_version !== version)) throw new Error("The capture has inconsistent plan versions.")
  const raw = "timeline" in value ? value.timeline : []
  if (!Array.isArray(raw)) throw new Error("The capture timeline is invalid.")
  let previous = 0
  const timeline = raw.map((row: unknown): NativeRow => {
    if (!row || typeof row !== "object" || !("sequence" in row) || typeof row.sequence !== "number" ||
        !Number.isSafeInteger(row.sequence) || row.sequence <= previous ||
        !("kind" in row) || typeof row.kind !== "string" || !row.kind.trim() ||
        !("observed_at" in row) || typeof row.observed_at !== "string" ||
        !Number.isFinite(Date.parse(row.observed_at))) throw new Error("The capture timeline is invalid.")
    previous = row.sequence
    return row as NativeRow
  })
  const start_time = "start_time" in value && typeof value.start_time === "string" ? value.start_time : undefined
  const end_time = "end_time" in value && typeof value.end_time === "string" ? value.end_time : undefined
  return { run, start_time, end_time, platformId: id, source: "platform", events, status: value.status, timeline, jointScope: jointIdentity(value, events) }
}

// Sequence is the authoritative order. Preserve original event timestamps in
// evidence, even when two producers share a timestamp or their clocks disagree.
export function indexRecording({ events, timeline, source, run }: Recording) {
  const checkpoints: Workcell[] = []
  const times: number[] = []
  // The canonical replay cursor and the original sparse controller sequence
  // are different namespaces. Only the exporter's explicit mapping joins them.
  const unpaired = new Map((timeline ?? []).map(row => [row.sequence, row]))
  const entries: Entry[] = events.length ? events.map(event => {
    const entry = canonicalEntry(event)
    const controllerId = event.payload.controller_sequence
    const row = typeof controllerId === "number" ? unpaired.get(controllerId) : undefined
    if (row && row.kind === event.kind) {
      entry.native = row
      unpaired.delete(row.sequence)
    }
    return entry
  }) : (timeline ?? []).map(native => ({ sequence: native.sequence, timestamp: native.observed_at, native }))
  const unpairedRows = events.length ? [...unpaired.values()] : []
  let state = createWorkcell(run, source)
  function apply(current: Workcell, entry: Entry) {
    // Redaction gaps sever observation continuity. A controller projection has
    // no canonical device state and cannot authorize carrying a marker forward.
    if (!entry.event) return createWorkcell(run, source, { afterSequence: entry.sequence })
    if (current.sequence + 1 !== entry.sequence) current = createWorkcell(run, source, { afterSequence: entry.sequence - 1 })
    return applyWorkcellEvent(current, entry.event)
  }
  const stride = 128
  entries.forEach((entry, i) => {
    if (i % stride === 0) checkpoints.push(state)
    times.push(Math.max(times[i - 1] ?? -Infinity, Date.parse(entry.timestamp)))
    state = apply(state, entry)
  })
  function stateAt(index: number) {
    const block = Math.floor(index / stride)
    let current = checkpoints[block]
    for (let i = block * stride; i <= index; i++) current = apply(current, entries[i])
    return current
  }
  function indexAt(time: number) {
    let lo = 0, hi = times.length
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2)
      if (times[mid] <= time) lo = mid + 1
      else hi = mid
    }
    return Math.max(0, lo - 1)
  }
  return { entries, times, stateAt, indexAt, unpairedRows }
}
