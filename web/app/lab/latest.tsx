"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { request } from "../../src/client/transport"
import styles from "./lab.module.css"

type Capture = { source: string; platform_run_id: string; status: string; start_time?: string; event_window?: { earliest_at?: string } }

export function LatestRecording() {
  const [record, setRecord] = useState<{ level: number; id: string; status: string }>()
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const latest = await request("/api/levels", value => {
          if (!value || typeof value !== "object" || !("levels" in value) || !Array.isArray(value.levels)) return
          return value.levels.flatMap(level => (Array.isArray(level.captures) ? level.captures as Capture[] : []).flatMap(run => {
            const time = Date.parse(run.start_time ?? run.event_window?.earliest_at ?? "")
            return run.source === "platform" && run.platform_run_id && Number.isFinite(time) ?
              [{ level: Number(level.level), id: run.platform_run_id, status: run.status, time }] : []
          })).sort((a, b) => b.time - a.time)[0]
        }, { signal: controller.signal })
        if (!controller.signal.aborted) setRecord(latest)
      } catch { /* The full register remains available while its latest record is unavailable. */ }
      finally { if (!controller.signal.aborted) timer = setTimeout(read, 30_000) }
    }
    timer = setTimeout(read, 0)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])
  return record ? <Link className={styles.latest} href={"/lab?" + new URLSearchParams({ level: String(record.level), capture: record.id })}>
    <strong>Open latest platform run ↗</strong><small>Level {record.level} · {record.status.replaceAll("_", " ")}</small></Link>
    : <Link className={styles.latest} href="/levels">Browse platform recordings ↗</Link>
}
