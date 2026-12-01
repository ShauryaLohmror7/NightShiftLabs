import type { ExecutionEvent } from "./contracts.generated"

const MAX_RECORDING_BYTES = 8 * 1024 * 1024

export async function readRecording(file: File, decode: (value: unknown) => ExecutionEvent) {
  if (file.size > MAX_RECORDING_BYTES) throw new Error("Choose a recording smaller than 8 MiB.")
  const text = (await file.text()).trim()
  if (!text) throw new Error("This recording is empty.")
  let rows: unknown
  try {
    rows = text.startsWith("[") ? JSON.parse(text) : text.split(/\r?\n/).map(line => JSON.parse(line))
  } catch {
    throw new Error("Choose a JSON array or one JSON event per line.")
  }
  if (!Array.isArray(rows) || !rows.length) throw new Error("This recording contains no events.")
  const ids = new Set<string>()
  const events: ExecutionEvent[] = []
  for (const [index, raw] of rows.entries()) {
    let event: ExecutionEvent
    try { event = decode(raw) }
    catch { throw new Error(`Event ${index + 1} does not match the v1 contract.`) }
    const previous = events.at(-1)
    if (previous && (previous.run_id !== event.run_id || previous.sequence + 1 !== event.sequence)) {
      throw new Error(`Event ${index + 1} changes run or breaks the sequence.`)
    }
    if (ids.has(event.event_id)) throw new Error(`Event ${index + 1} repeats an event ID.`)
    ids.add(event.event_id)
    events.push(event)
  }
  return events
}
