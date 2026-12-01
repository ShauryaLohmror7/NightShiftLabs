import Link from "next/link"
import type { FaultScenario } from "../../src/client/contracts.generated"
import { compareReports, planHref, type ScenarioResult, type StressReport } from "./scenarios"
import styles from "./chaos.module.css"

const expected = { stop: "Stop safely", escalate: "Escalate to an operator", recover: "Recover safely" }
const outcomes = { passed: "Passed", failed: "Failed", blocked: "Blocked" }

export function Fault({ scenario }: { scenario: FaultScenario }) {
  return <>
    <strong>{scenario.error}</strong>
    <div className={styles.meta}>{scenario.scenario_id}</div>
    <p>Expected response<br /><b>{expected[scenario.expected_response]}</b></p>
    <small>Fault source · {scenario.source_ref}</small>
  </>
}

function Finding({ result, report, experiment, version }: {
  result?: ScenarioResult; report?: StressReport; experiment: string; version: string
}) {
  if (!result) return <span>{report ? "Absent from report" : "No completed test"}</span>
  return <>
    <span className={styles.verdict} data-outcome={result.outcome}>{outcomes[result.outcome]}</span>
    <p>Affected action<br /><Link href={planHref(experiment, version, result.scenario.action_id)}>
      <code>{result.scenario.action_id}</code></Link></p>
    <small>Evidence IDs</small>
    {result.evidence_ids.length ? <ul className={styles.ids}>
      {result.evidence_ids.map((id, i) => <li key={i}><code>{id}</code></li>)}
    </ul> : <div>None supplied</div>}
  </>
}

export function Matrix({ experiment, baseline, revised, reports }: {
  experiment: string; baseline: string; revised?: string; reports: ReadonlyMap<string, StressReport>
}) {
  const before = reports.get(baseline)
  const after = revised ? reports.get(revised) : undefined
  const rows = compareReports(before, after)
  return <section aria-labelledby="matrix-heading">
    <h2 id="matrix-heading">Scenario matrix</h2>
    {!rows.length ? <p>{before || after ? "The test returned no scenarios." :
      "Run a local stress test to see outcomes and evidence for this plan."}</p> :
      <div className={styles.scroll} tabIndex={0} role="region" aria-label="Scenario comparison">
        <table className={styles.matrix}>
          <caption>Local mock outcomes · Latest completed test in this view for each version</caption>
          <thead><tr><th scope="col">Injected fault</th><th scope="col">Baseline · {baseline}</th>
            {revised && <th scope="col">Revision · {revised}</th>}</tr></thead>
          <tbody>{rows.map(([key, row]) => <tr key={key}>
            <th scope="row"><Fault scenario={row.scenario} /></th>
            <td><Finding experiment={experiment} version={baseline} report={before} result={row.baseline} /></td>
            {revised && <td><Finding experiment={experiment} version={revised} report={after} result={row.revised} /></td>}
          </tr>)}</tbody>
        </table>
      </div>}
  </section>
}
