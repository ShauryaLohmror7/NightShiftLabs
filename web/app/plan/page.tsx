"use client"

import dynamic from "next/dynamic"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Component, Suspense, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"
import { ApiError } from "../../src/client/transport"
import type { ValidationResult, WorkflowPlan } from "../../src/client/contracts.generated"
import { bundledExample, checkVersion, loadReview, revise, type Review } from "./data"
import { ActionDetails, Issues, RevisionDiff } from "./details"
import { connections, planUrl } from "./model"
import { RevisionReasonEvidence, readRevisionReason, type RevisionReason } from "../revision-reason"
import {MidnightReview} from "./midnight-review"
import { AgentPreparation } from "./preparation"
import { OfficialImplementation } from "./implementation"
import "./plan.css"

const Graph = dynamic(() => import("./graph"), { ssr: false, loading: () => <p role="status">Loading graph…</p> })

class GraphBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed
      ? <p role="alert">The graph is unavailable. Select Action list to inspect this version.</p>
      : this.props.children
  }
}

function message(error: unknown) {
  if (error instanceof ApiError && error.body && typeof error.body === "object" &&
    "message" in error.body && typeof error.body.message === "string") {
    return `HTTP ${error.status} · ${error.body.message}`
  }
  return error instanceof Error ? error.message : "The request failed."
}

function RevisionRequest({ plan, accept }: { plan: WorkflowPlan, accept: (child: WorkflowPlan) => void }) {
  const [reason, setReason] = useState("")
  const [suggestion, setSuggestion] = useState<RevisionReason | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState("")
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const lock = useRef(false)
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (lock.current || !reason.trim()) return
    lock.current = true
    setPending(true)
    setError("")
    setSuggestion(null)
    try {
      const child = await revise(plan, reason)
      accept(child)
      if (mounted.current) {
        window.history.pushState(null, "", planUrl(plan.experiment_id, child.plan_version))
      }
    } catch (e) {
      if (mounted.current) {
        setError(message(e))
        setSuggestion(readRevisionReason(e, plan.plan_version, reason.trim()))
      }
    }
    finally { lock.current = false; setPending(false) }
  }
  return <form className="plan-form" onSubmit={submit}>
    <label htmlFor="plan-reason">Reason for a new revision</label>
    <textarea id="plan-reason" value={reason} onChange={event => setReason(event.target.value)} required rows={2} />
    <button disabled={pending || !reason.trim()}>{pending ? "Requesting…" : "Request revision"}</button>
    {error && <p role="alert">{error}</p>}
    {suggestion?.parent === plan.plan_version && <RevisionReasonEvidence result={suggestion} value={reason} change={setReason} disabled={pending}/>}
  </form>
}

function Validation({ plan, result, fixture, record, inspect }: {
  plan: WorkflowPlan, result?: ValidationResult, fixture: boolean,
  record: (result: ValidationResult) => void, inspect: (id: string) => void,
}) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState("")
  async function validate() {
    setPending(true)
    setError("")
    try { record(await checkVersion(plan)) }
    catch (e) { setError(message(e)) }
    finally { setPending(false) }
  }
  return <section aria-label="Validation" className="plan-section">
    <div className="plan-head"><h2>Validation</h2>
      {!fixture && <button onClick={validate} disabled={pending}>{pending ? "Checking…" : "Validate version"}</button>}
    </div>
    <p role="status">{result ? `Verdict · ${result.status}` : "No validation result for this version."}</p>
    {error && <p role="alert">{error}</p>}
    {result && <Issues issues={result.issues} plan={plan} inspect={inspect} />}
  </section>
}

function ReviewPage({ experiment, version, actionId, run, retry }: {
  experiment: string | null, version: string | null, actionId: string | null, run: string | null, retry: () => void
}) {
  const fixture = experiment === null
  const [review, setReview] = useState<Review | null>(fixture ? bundledExample : null)
  const [error, setError] = useState("")
  const [checks, setChecks] = useState(() => new Map<string, ValidationResult>())
  const [list, setList] = useState(false)
  const graphHeading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    let current = true
    loadReview(experiment).then(data => { if (current) setReview(data) })
      .catch(e => { if (current) setError(message(e)) })
    return () => { current = false }
  }, [experiment])

  const versions = review?.versions ?? []
  const plan = version !== null ? versions.find(p => p.plan_version === version)
    : fixture ? versions[0] : versions.at(-1)
  const result = plan && (checks.get(plan.plan_version) ??
    (review?.validation?.plan_version === plan.plan_version ? review.validation : undefined))
  const issues = result?.issues ?? []
  const selected = plan?.actions.find(a => a.action_id === actionId) ??
    plan?.actions.find(a => issues.some(i => i.action_id === a.action_id)) ?? plan?.actions[0]

  function inspect(id: string) {
    if (plan) window.history.replaceState(null, "", planUrl(experiment, plan.plan_version, id, run))
  }
  function inspectIssue(id: string) {
    inspect(id)
    graphHeading.current?.focus()
  }

  return <article className="workspace plan-review">
    <header>
      <Link href={planUrl(experiment, version ?? undefined, undefined, run).replace("/plan", "/studio")}>← Protocol studio</Link>
      <h1>Workflow plan</h1>
      {review && <p className="plan-source">{review.source} <span> / </span> <code>{experiment ?? versions[0]?.experiment_id}</code></p>}
    </header>
    {error && <div role="alert" className="plan-alert">{fixture ? "Showing the bundled local fixture. " : ""}{error} <button onClick={retry}>Retry</button></div>}
    {!review && !error && <p role="status">Loading plan history…</p>}
    {review && !versions.length && <p>No plan versions have been published for this experiment. <button onClick={retry}>Refresh history</button></p>}
    {experiment && !run && review?.source === "Local mock" && <AgentPreparation key={experiment} experiment={experiment}/>}
    {experiment && <OfficialImplementation key={experiment} experiment={experiment} />}
    {!!versions.length && <nav aria-label="Version timeline" className="plan-history">
      <div className="plan-head"><h2>Version history</h2>
        {!fixture && <button className="plan-text-button" onClick={retry}>Refresh history</button>}</div>
      <ol>{versions.map(p => <li key={p.plan_version}><Link scroll={false} aria-current={p === plan ? "page" : undefined}
        href={planUrl(experiment, p.plan_version, undefined, p.plan_version === version ? run : null)}><strong>{p.plan_version}</strong>
        <small>{p.parent_version ? "From " + p.parent_version : "Initial plan"}</small></Link></li>)}</ol>
    </nav>}
    {review && versions.length > 0 && !plan && <p role="alert">Version {version} is unavailable. Select a version above.</p>}
    {plan && <>
      <section className="plan-section" aria-label="Workflow actions">
        <div className="plan-head"><div><small>Plan {plan.plan_version}</small>
          <h2 ref={graphHeading} tabIndex={-1}>Workflow actions</h2></div>
          <div className="plan-switch" role="group" aria-label="Action view">
            <button aria-pressed={!list} onClick={() => setList(false)}>Graph</button>
            <button aria-pressed={list} onClick={() => setList(true)}>Action list</button>
          </div>
        </div>
        {actionId !== null && !plan.actions.some(a => a.action_id === actionId) &&
          <p role="status">Action {actionId} is unavailable in this version.</p>}
        <div className="plan-grid">
          {list ? <ol aria-label="Action list" className="plan-list">{plan.actions.map(a => <li key={a.action_id}>
            <button className="plan-text-button" aria-pressed={a === selected} onClick={() => inspect(a.action_id)}>{a.action_id}</button>
            <div><code>{a.operation}</code></div>
            {issues.filter(i => i.action_id === a.action_id).map((i, index) => <small className="plan-severity" key={index}>{i.severity} · {i.rule_id}</small>)}
            {connections(a).map(link => <div key={link.source}>{link.source} → {a.action_id} · {link.label}</div>)}
          </li>)}</ol> :
            <GraphBoundary key={plan.plan_version}><Graph plan={plan} issues={issues} selected={selected?.action_id} inspect={inspect} /></GraphBoundary>}
          {selected && <ActionDetails action={selected} />}
        </div>
      </section>
      <div className="plan-columns">
        <Validation key={plan.plan_version} plan={plan} result={result} fixture={fixture} inspect={inspectIssue}
          record={value => setChecks(previous => new Map(previous).set(value.plan_version, value))} />
        <section className="plan-section" aria-label="Revision diff"><h2>Revision diff</h2>
          <p>{plan.reason}</p>
          {!!plan.evidence_ids?.length && <p>Evidence · <code>{plan.evidence_ids.join(", ")}</code></p>}
          <RevisionDiff plan={plan} parent={versions.find(p => p.plan_version === plan.parent_version)} />
          {!fixture && plan === versions.at(-1) && <RevisionRequest key={plan.plan_version} plan={plan} accept={child =>
            setReview(previous => previous && !previous.versions.some(p => p.plan_version === child.plan_version)
              ? { ...previous, versions: [...previous.versions, child] } : previous)} />}
        </section>
      </div>
    </>}
  </article>
}

function QueryReview() {
  const query = useSearchParams()
  const experiment = query.get("experiment")
  const [attempt, setAttempt] = useState(0)
  if(query.get("demo")==="midnight-express" && experiment)return <MidnightReview key={experiment+"/"+query.get("version")} experiment={experiment} version={query.get("version")}/>
  return <ReviewPage key={JSON.stringify([experiment, attempt])} experiment={experiment}
    run={query.get("run")} version={query.get("version")} actionId={query.get("action")} retry={() => setAttempt(n => n + 1)} />
}

export default function PlanPage() {
  return <Suspense fallback={<p role="status">Loading plan history…</p>}><QueryReview /></Suspense>
}
