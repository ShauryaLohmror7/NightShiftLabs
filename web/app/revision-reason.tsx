"use client"

import { useState } from "react"
import { ApiError } from "../src/client/transport"
import { wire } from "../src/client/wire"

export type RevisionReason = { parent: string; submitted: string; suggested: string; rule: string }

export function readRevisionReason(error: unknown, parent: string, submitted: string): RevisionReason | null {
  if (!(error instanceof ApiError) || error.status !== 409 || error.code !== "planning.revision_reason") return null
  try {
    const { issues } = wire("ErrorEnvelope")(error.body)
    const issue = issues?.find(item => item.rule_id === "planning.revision_reason" &&
      item.source_ref === parent && item.actual === submitted)
    if (!issue || typeof issue.expected !== "string" || !issue.expected.trim()) return null
    return {parent: issue.source_ref, submitted, suggested: issue.expected, rule: issue.rule_id}
  } catch { return null }
}

export function RevisionReasonEvidence({ result, value, change, disabled }: {
  result: RevisionReason; value: string; change: (reason: string) => void; disabled: boolean
}) {
  const [before, setBefore] = useState<string | null>(null)
  return <section aria-label="Revision reason evidence">
    <strong>Suggested revision reason</strong>
    <p>{result.suggested}</p>
    <details><summary>Inspect planner response</summary>
      <dl><dt>Referenced parent version</dt><dd><code>{result.parent}</code></dd>
        <dt>Rule</dt><dd><code>{result.rule}</code></dd>
        <dt>Submitted reason</dt><dd>{result.submitted}</dd></dl>
    </details>
    {value !== result.suggested ? <button type="button" disabled={disabled} onClick={() => {
      setBefore(value); change(result.suggested)
    }}>Use suggested revision reason</button> : before !== null && <button type="button" disabled={disabled}
      onClick={() => { change(before); setBefore(null) }}>Restore previous note</button>}
  </section>
}
