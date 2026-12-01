"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import styles from "./implementation.module.css"

type Definition = { function: string; name: string; path: string; line: number; source: string }
type Implementation = { package: string; manifest: string } & (
  { error: string } | { entrypoint: Definition; phases: Definition[]
    parallel_calls: { line: number; source: string; phases: string[] }[] }
)
type Official = {
  level: number; protocol_path: string; packages: Implementation[]; development_path: string
  development: { stage: string; source: string; updated_at: string; reason: string; evidence_refs: string[] } | null
}

function Source({ definition }: { definition: Definition }) {
  return <details className={styles.source}>
    <summary>{definition.name} <code>{definition.function}</code></summary>
    <p>{definition.path} · line {definition.line}</p>
    <pre tabIndex={0}><code>{definition.source}</code></pre>
  </details>
}

export function OfficialImplementation({ experiment }: { experiment: string }) {
  const [data, setData] = useState<Official | null>()
  const [error, setError] = useState("")
  useEffect(() => {
    const controller = new AbortController()
    async function read() {
      try {
        const response = await fetch("/api/experiments/" + encodeURIComponent(experiment) + "/implementation", {
          signal: controller.signal, cache: "no-store",
        })
        if (!response.ok) throw new Error("Workflow source lookup returned HTTP " + response.status)
        const result = await response.json() as { experiment_id: string; official: Official | null }
        if (result.experiment_id !== experiment) throw new Error("Workflow source selection changed.")
        if (!controller.signal.aborted) { setData(result.official); setError("") }
      } catch (issue) {
        if (!controller.signal.aborted) setError(issue instanceof Error ? issue.message : "Workflow source unavailable.")
      }
    }
    void read()
    return () => controller.abort()
  }, [experiment])
  if (error) return <p role="status">{error}</p>
  if (!data) return null
  return <section className={styles.panel} aria-labelledby="official-workflow-heading">
    <div className={styles.heading}><div><small>Repository source · Level {data.level}</small>
      <h2 id="official-workflow-heading">Official workflow implementation</h2></div>
      <Link href="/levels">Benchmark center ↗</Link></div>
    <p className={styles.meta}>{data.protocol_path}</p>
    {data.packages.length === 0 && <p>No implementation package for this level is present in this checkout.</p>}
    {data.packages.map(pkg => <article key={pkg.package}><h3>{pkg.package}</h3>
      <p className={styles.meta}>{pkg.manifest}</p>
      {"error" in pkg ? <p>{pkg.error}</p> : <>
        <h4>Workflow entrypoint</h4><Source definition={pkg.entrypoint}/>
        <h4>Phases in source</h4>
        {pkg.phases.length ? pkg.phases.map(p => <Source definition={p} key={p.path + p.function}/>) :
          <p>No phase definitions resolved from this entrypoint.</p>}
        {pkg.parallel_calls.map(call => <div key={call.line} className={styles.parallel}>
          <strong>Concurrent call · line {call.line}</strong>
          {call.phases.length > 0 && <p>{call.phases.join(" + ")}</p>}
          <pre tabIndex={0}><code>{call.source}</code></pre>
        </div>)}
      </>}
    </article>)}
    {data.development && <details className={styles.record}><summary>Development record · {data.development.stage.replaceAll("_"," ")}</summary>
      <p>{data.development.reason}</p><small>{data.development.source} · {data.development.updated_at}</small>
      <p className={styles.meta}>{data.development_path}</p>
      {data.development.evidence_refs.length > 0 && <ul>{data.development.evidence_refs.map(ref => <li key={ref}><code>{ref}</code></li>)}</ul>}
    </details>}
  </section>
}
