"use client"
import { useEffect, useState } from "react"
import Link from "next/link"
import { ConnectorInventory } from "./inventory"
import { request } from "../../src/client/transport"
import { CaptureLinks, DevelopmentRecord, RunEvidence, type Development, type RecordedRun } from "./evidence"
import { DevelopmentArtifacts, type ArtifactIndex } from "./artifacts"
import styles from "./levels.module.css"

type Level = { level: number; title: string; protocol: string; purpose: string; workflows: string[];
  artifacts?: ArtifactIndex | null; unreadable_artifacts?: boolean; captures: RecordedRun[]; unreadable_captures: number; development: Development | null; unreadable_development: boolean }
function catalog(input: unknown): Level[] {
  if (!input || typeof input !== "object" || !("levels" in input) || !Array.isArray(input.levels) ||
      input.levels.length !== 8 || input.levels.some((v, i) =>
        v?.level !== i + 1 || !Array.isArray(v.captures) || !Array.isArray(v.workflows) ||
        v.captures.some((run: RecordedRun) => !run?.event_window || run.source !== "platform" || !run.platform_run_id) ||
        (v.development != null && (!Array.isArray(v.development.evidence_refs) || typeof v.development.stage !== "string")))) {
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
  const verified=rows?.filter(row=>row.captures.some(run=>run.verification==="passed")).length
  const awaiting=rows?.filter(row=>row.captures[0]?.status==="awaiting_operator").length
  return <section className="workspace"><p className="overline">Eight challenge levels</p><h1>Benchmark center</h1>
    <p>Browse local workflow packages and the platform runs recorded by the execution controller.</p>
    <div className={styles.summary}><strong>{completed ?? "…"} / 8 levels with a recorded completion</strong>
      <span>{verified ?? "…"} with verified results</span><span>{awaiting ?? "…"} awaiting operator</span>
      <button onClick={() => setRevision(n => n + 1)}>Refresh evidence</button></div>
    {rows && <nav className={styles.registerNav} aria-label="Challenge level status">{rows.map(row=>{
      const stage = row.captures[0]?.status ?? row.development?.stage ?? "not_started"
      return <a key={row.level} href={"#level-"+row.level} data-stage={stage}>
        <b>L{row.level}</b><span>{stage.replaceAll("_"," ")}</span></a>
    })}</nav>}
    <ConnectorInventory revision={revision}/>
    {error && <p role="alert">{error}</p>}{!rows && !error && <p role="status">Loading challenge records…</p>}
    {rows?.map(row => <article id={"level-"+row.level} className={styles.row} key={row.level}>
      <div className={styles.level}>Level {row.level}</div>
      <div><h2>{row.title}</h2><p>{row.purpose}</p><small>{row.workflows.length ? row.workflows.join(", ") : "No local workflow package"}</small>
        <DevelopmentRecord record={row.development} unreadable={row.unreadable_development}/>
        <DevelopmentArtifacts index={row.artifacts} unreadable={row.unreadable_artifacts}/>
        <p className={styles.pending}>Organizer gate and submission review pending</p>
      </div>
      <div className={styles.evidence}>{row.unreadable_captures > 0 && <p role="alert">{row.unreadable_captures} recording(s) could not be verified.</p>}
        {row.captures.length ? <><h3>Recorded runs ({row.captures.length})</h3>
          {row.captures.map(run => <div key={run.platform_run_id} className={styles.record}>
            <Link href={"/levels/" + row.level + "/" + encodeURIComponent(run.platform_run_id)}>{run.platform_run_id}</Link>
            <RunEvidence run={run}/><CaptureLinks level={row.level} id={run.platform_run_id}/>
          </div>)}</> : <span>{row.level === 8 ? "Replay pending. The workcell opens here when the controller publishes a Level 8 recording." : "Awaiting platform evidence"}</span>}</div>
    </article>)}
  </section>
}
