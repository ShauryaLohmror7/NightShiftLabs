import { Preview, RunConsole } from "./console"
import styles from "./operator.module.css"

export default async function OperatorPage({ searchParams }: {
  searchParams: Promise<{ run?: string | string[] }>
}) {
  const { run } = await searchParams
  return <section className={`workspace ${styles.console}`}>
    <h1>Operator console</h1>
    {run === undefined ? <Preview/> : typeof run === "string" && run.trim()
      ? <RunConsole key={run} runId={run}/> : <p role="alert">Open the console with a single run ID.</p>}
  </section>
}
