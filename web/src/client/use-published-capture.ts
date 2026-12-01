"use client"

import { useEffect, useRef, useState } from "react"
import { request } from "./transport"

type Row = { sequence: number }
type CaptureShape = {
  status?: string
  events: readonly (Row & { event_id: string; payload: Record<string, unknown> })[]
  timeline?: readonly Row[]
}
const POLL_MS = 10_000

export function terminalCapture(status?: string) {
  return status === "completed" || status === "failed" || status === "stopped"
}

function extendsRows(previous: readonly Row[], next: readonly Row[]) {
  return previous.length <= next.length && previous.every((row, i) => row.sequence === next[i].sequence &&
    JSON.stringify(row) === JSON.stringify(next[i]))
}

function checkGrowth(previous: CaptureShape, next: CaptureShape) {
  if (!extendsRows(previous.events, next.events) || !extendsRows(previous.timeline ?? [], next.timeline ?? [])) {
    throw new Error("The new export conflicts with observations already loaded.")
  }
  if (!previous.events.length && next.events.length && previous.timeline?.length) {
    const linked = new Set(next.events.map(event => event.payload.controller_sequence))
    if (previous.timeline.some(row => !linked.has(row.sequence))) {
      throw new Error("The updated export lacks a mapping for an earlier controller observation.")
    }
  }
}

export function usePublishedCapture<T extends CaptureShape>(level: string, id: string, decode: (body: unknown, level: string, id: string) => T) {
  const [capture, setCapture] = useState<T>()
  const latest = useRef<T>(undefined)
  const [error, setError] = useState("")
  const [checked, setChecked] = useState<string>()
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const path = "/api/levels/" + encodeURIComponent(level) + "/captures/" + encodeURIComponent(id)
        const next = await request(path, raw => decode(raw, level, id), { signal: controller.signal })
        if (controller.signal.aborted) return
        if (latest.current) checkGrowth(latest.current, next)
        if (!latest.current || JSON.stringify(latest.current) !== JSON.stringify(next)) {
          latest.current = next
          setCapture(next)
        }
        setChecked(new Date().toISOString())
        setError("")
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "The published capture is unavailable.")
      } finally {
        if (!controller.signal.aborted && !terminalCapture(latest.current?.status)) timer = setTimeout(read, POLL_MS)
      }
    }
    void read()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [level, id, decode, refresh])
  return { capture, error, checked, refresh: () => setRefresh(n => n + 1) }
}
