"use client"
import { useEffect, useState } from "react"
import Link from "next/link"
import { request } from "../../src/client/transport"
import styles from "./levels.module.css"

type Capture = { platform_run_id: string; status: string; verification: string; event_count: number; has_result: boolean }
type Level = { level: number; title: string; protocol: string; purpose: string; workflows: string[]; captures: Capture[]; unreadable_captures: number }
function catalog(input: unknown): Level[] {
  if (!input || typeof input !== "object" || !("levels" in input) || !Array.isArray(input.levels) ||
      input.levels.length !== 8 || input.levels.some((v, i) => v.level !== i + 1 || !Array.isArray(v.captures) || !Array.isArray(v.workflows))) {
    throw new Error("The challenge register is unavailable.")
  }
  return input.levels
}
export default function Levels() {
  const [rows, setRows] = useState<Level[]>()
  const [error, setError] = useState("")
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const rows = await request("/api/levels", catalog, { signal: controller.signal })
        if (!controller.signal.aborted) { setRows(rows); setError("") }
      } catch {
        if (!controller.signal.aborted) setError("The evidence register could not refresh. Previously loaded records may be stale.")
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 15000)
      }
    }
    void refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [revision])

  const completed = rows?.filter(row => row.captures.some(run => run.status === "completed")).length
  return <section className="workspace"><p className="overline">Challenge register</p><h1>Eight levels</h1>
    <p>Workflow availability comes from this checkout. Platform completion requires a recorded controller status.</p>
    <div className={styles.summary}><strong>{completed ?? "…"} / 8 levels with a recorded completion</strong>
      <button onClick={() => setRevision(n => n + 1)}>Refresh evidence</button></div>
    {error && <p role="alert">{error}</p>}{!rows && !error && <p role="status">Loading challenge records…</p>}
    {rows?.map(row => <article className={styles.row} key={row.level}>
      <div className={styles.level}>Level {row.level}</div>
      <div><h2>{row.title}</h2><p>{row.purpose}</p><small>{row.workflows.length ? row.workflows.join(", ") : "No local workflow package"}</small></div>
      <div className={styles.evidence}>{row.unreadable_captures > 0 && <p role="alert">{row.unreadable_captures} recording(s) could not be verified.</p>}
        {row.captures.length ? row.captures.map(run => <p key={run.platform_run_id}>
          <Link href={"/levels/" + row.level + "/" + encodeURIComponent(run.platform_run_id)}>Platform recording · {run.status}</Link><br/>
          <small>{run.event_count} events · Scientific verdict {run.verification}</small>
        </p>) : <span>Awaiting platform evidence</span>}</div>
    </article>)}
  </section>
}
