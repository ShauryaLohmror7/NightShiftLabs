import type { Decoder } from "./transport"

type CursorEvent = { sequence: number; run_id: string }
export type StreamStatus = "connecting" | "connected" | "reconnecting" | "stale" | "invalid"
type Options<T extends CursorEvent> = {
  runId: string
  after?: number
  url: (after: number) => string
  decode: Decoder<T>
  onEvent: (event: T) => void
  onStatus: (status: StreamStatus) => void
  eventName?: string
  staleAfterMs: number
  connect?: (url: string) => EventSource
}

// The applied sequence is the cursor. An invalid or missing event must never advance it.
export function observe<T extends CursorEvent>(options: Options<T>): () => void {
  let cursor = options.after ?? 0
  let source: EventSource | undefined
  let retry: ReturnType<typeof setTimeout> | undefined
  let stale: ReturnType<typeof setTimeout> | undefined
  let delay = 500
  let stopped = false

  function stop() {
    stopped = true
    source?.close()
    clearTimeout(stale)
    clearTimeout(retry)
  }
  function markActive() {
    options.onStatus("connected")
    clearTimeout(stale)
    stale = setTimeout(() => options.onStatus("stale"), options.staleAfterMs)
  }
  function reconnect() {
    if (stopped || retry !== undefined) return
    source?.close()
    clearTimeout(stale)
    options.onStatus("reconnecting")
    retry = setTimeout(() => { retry = undefined; open() }, delay)
    delay = Math.min(delay * 2, 10000)
  }
  function open() {
    if (stopped) return
    const stream = (options.connect ?? (url => new EventSource(url)))(options.url(cursor))
    source = stream
    stream.onopen = markActive
    stream.onerror = reconnect
    stream.addEventListener("heartbeat", markActive)
    stream.addEventListener(options.eventName ?? "message", (raw: MessageEvent<string>) => {
      if (stopped || source !== stream || retry !== undefined) return
      try {
        const event = options.decode(JSON.parse(raw.data))
        if (event.run_id !== options.runId || !Number.isSafeInteger(event.sequence) || event.sequence < 1) {
          throw new Error("Invalid event identity")
        }
        if (event.sequence <= cursor) return
        if (event.sequence !== cursor + 1) { reconnect(); return }
        options.onEvent(event)
        cursor = event.sequence
        delay = 500
        markActive()
      } catch {
        stop()
        options.onStatus("invalid")
      }
    })
  }
  options.onStatus("connecting")
  open()
  return stop
}
