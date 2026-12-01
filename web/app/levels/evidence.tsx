import { WashFinding, type WashCheck } from "../wash-finding"
import Link from "next/link"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import styles from "./levels.module.css"

export type EventWindow = { earliest_at: string | null; latest_at: string | null; span_s: number | null }
export type Summary = {
  wash_check?: WashCheck|null; source: "platform"; platform_run_id: string; run_id: string | null; plan_version: string | null;
  status: string; verification: string; start_time: string | null; end_time: string | null;
  duration_s: number | null; event_window: EventWindow
}
type Observation = { sequence: number; observed_at: string; kind: string; [field: string]: unknown }
export type Capture = Summary & { events: ExecutionEvent[]; timeline: Observation[];
  reported_result: Record<string, unknown> | null; original_result_line: string | null }
export type RecordedRun = Summary & { event_count: number; has_result: boolean }
type Stage = { stage: string; reason: string; source: string; updated_at: string; evidence_refs: string[];
  revision?: number; platform_run_id?: string | null }
export type Development = Stage & { history?: Stage[] }

export function CaptureLinks({ level, id }: { level: string | number; id: string }) {
  const query = new URLSearchParams({ level: String(level), capture: id }).toString()
  return <div className={styles.links}>
    <Link href={"/lab?" + query}>Replay in workcell</Link>
    <Link href={"/reports?" + query}>View report</Link>
  </div>
}

export function DevelopmentRecord({ record, unreadable }: { record: Development | null; unreadable: boolean }) {
  if (unreadable) return <p role="alert">Development record could not be read.</p>
  if (!record) return <p>Development stage pending</p>
  return <details>
    <summary>Development · {record.stage.replaceAll("_", " ")}</summary>
    <p>{record.reason}</p>
    <small>{record.source} · <time>{record.updated_at}</time></small>
    {record.evidence_refs.length > 0 && <ul aria-label="Development evidence references">
      {record.evidence_refs.map((ref, i) => <li key={i}><code>{ref}</code></li>)}
    </ul>}
    {record.history && record.history.length > 1 && <details>
      <summary>Stage history ({record.history.length})</summary>
      <ol>{record.history.map(entry => <li key={entry.revision}>
        <strong>{entry.stage.replaceAll("_", " ")}</strong> · {entry.source} · <time>{entry.updated_at}</time>
        <p>{entry.reason}</p>
        {entry.platform_run_id && <code>{entry.platform_run_id}</code>}
      </li>)}</ol>
    </details>}
  </details>
}

export function RunEvidence({ run }: { run: RecordedRun }) {
  return <>{run.wash_check && <WashFinding value={run.wash_check}/>}<dl className={styles.facts}>
    <dt>Platform execution</dt><dd>{run.status}</dd>
    <dt>Scientific verdict</dt><dd>{run.verification}</dd>
    <dt>RESULT</dt><dd>{run.has_result ? "Recorded" : "Pending"}</dd>
    <dt>{run.end_time ? "Platform end" : "Latest recorded event"}</dt><dd>{run.end_time ?? run.event_window.latest_at ?? "Unknown"}</dd>
    <dt>Run duration</dt><dd>{run.duration_s == null ? "Unknown" : run.duration_s + " s"}</dd>
  </dl></>
}
