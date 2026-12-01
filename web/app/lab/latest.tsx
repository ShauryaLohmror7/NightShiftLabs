"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { request } from "../../src/client/transport"
import styles from "./lab.module.css"

type Capture = {
  source: string; platform_run_id: string; status: string; start_time?: string
  event_window?: { earliest_at?: string }; event_count?: number; verification?: string
}

export function LatestRecording() {
  const [record, setRecord] = useState<{ level: number; id: string; status: string; verified: boolean }>()
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const latest = await request("/api/levels", value => {
          if (!value || typeof value !== "object" || !("levels" in value) || !Array.isArray(value.levels)) return
          const recordings = value.levels.flatMap(level => (Array.isArray(level.captures) ? level.captures as Capture[] : []).flatMap(run => {
            const time = Date.parse(run.start_time ?? run.event_window?.earliest_at ?? "")
            return run.source === "platform" && run.platform_run_id && Number.isFinite(time) && (run.event_count ?? 0) > 1 ?
              [{ level: Number(level.level), id: run.platform_run_id, status: run.status, time, verified: run.verification === "passed" }] : []
          })).sort((a, b) => b.time - a.time)
          return recordings.find(run => run.level === 7 && run.status === "completed" && run.verified) ?? recordings[0]
        }, { signal: controller.signal })
        if (!controller.signal.aborted) setRecord(latest)
      } catch { /* The full register remains available while its latest record is unavailable. */ }
      finally { if (!controller.signal.aborted) timer = setTimeout(read, 30_000) }
    }
    timer = setTimeout(read, 0)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])
  return <div className={styles.replayPicker}>
    {record && <Link className={styles.latest} href={"/lab?" + new URLSearchParams({ level: String(record.level), capture: record.id })}>
      <strong>Open Level {record.level} replay</strong>
      <small>{record.level === 7 && record.verified ? "Plate transfers · centrifuges · reader" : record.status.replaceAll("_", " ")}</small>
    </Link>}
    <Link href="/levels">All recordings</Link>
  </div>
}
