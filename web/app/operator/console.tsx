"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { api, type RunStatus } from "../../src/client/api"
import { examples } from "./fixtures"
import { Prompt, type SendAnswer } from "./prompt"
import styles from "./operator.module.css"

type Snapshot = Awaited<ReturnType<typeof api.run>>
const statuses: Record<RunStatus, string> = {
  queued: "Queued", running: "Running", awaiting_operator: "Awaiting operator", completed: "Completed",
  stopped: "Stopped", failed: "Failed", blocked: "Blocked",
}
const sources = { local_mock: "Local mock", platform: "Platform simulation", replay: "Replay" }

function verify(runId: string, snapshot: Snapshot) {
  if (snapshot.run_id !== runId || (snapshot.status === "awaiting_operator") !== Boolean(snapshot.pending_form)) {
    throw new Error("The snapshot does not match the requested run or its pending state.")
  }
}

export function RunConsole({ runId }: { runId: string }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [error, setError] = useState("")
  const [authorizedForm, setAuthorizedForm] = useState<string | null>(null)
  const [reading, setReading] = useState(true)
  const [sending, setSending] = useState(false)
  const revision = useRef(0)
  const posting = useRef(false)
  const current = useRef<Snapshot | null>(null)
  const accept = useCallback((next: Snapshot) => {
    verify(runId, next)
    if (JSON.stringify(next) !== JSON.stringify(current.current)) {
      current.current = next
      setSnapshot(next)
    }
    setError("")
  }, [runId])

  const refresh = useCallback(async () => {
    if (posting.current) return
    const version = ++revision.current
    setReading(true)
    try {
      const next = await api.run(runId)
      if (revision.current !== version) return
      accept(next)
      const allowed = next.source === "platform" && next.pending_form
        ? await api.operatorCapability(runId).catch(() => null) : null
      if (revision.current === version) setAuthorizedForm(allowed)
    } catch (issue) {
      if (revision.current === version) setError(issue instanceof Error ? issue.message : "Could not load this run.")
    } finally {
      if (revision.current === version) setReading(false)
    }
  }, [runId, accept])

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      await refresh()
      if (active && !["completed", "stopped", "failed"].includes(current.current?.status ?? "")) {
        timer = setTimeout(poll, 5000)
      }
    }
    void poll()
    return () => {
      active = false
      clearTimeout(timer)
      revision.current += 1
    }
  }, [refresh])

  const send: SendAnswer = async (answers, key) => {
    const form = snapshot?.pending_form
    if (!snapshot || !canRespond || snapshot.status !== "awaiting_operator" || !form ||
        error || current.current !== snapshot || posting.current) throw new Error("Refresh the pending prompt.")
    posting.current = true
    const version = ++revision.current
    setSending(true)
    setReading(false)
    try {
      const next = await api.respond(runId, form.form_id, answers, key)
      if (revision.current !== version) return
      if (next.pending_form?.form_id === form.form_id || next.source !== snapshot.source || next.plan_version !== snapshot.plan_version) {
        throw new Error("The service returned an inconsistent receipt.")
      }
      accept(next)
    } finally {
      posting.current = false
      if (revision.current === version) setSending(false)
    }
  }
  const form = snapshot?.pending_form
  const canRespond = snapshot?.source === "local_mock" || (snapshot?.source === "platform" && Boolean(form) && authorizedForm === form?.form_id)
  return <>
    <dl className={styles.context}>
      <div><dt>Run</dt><dd>{runId}</dd></div>
      {snapshot && <>
        <div><dt>Source</dt><dd>{sources[snapshot.source]}</dd></div>
        <div><dt>Plan</dt><dd>{snapshot.plan_version}</dd></div>
        <div><dt>{error ? "Last known state" : "Run state"}</dt><dd>{statuses[snapshot.status]}</dd></div>
      </>}
    </dl>
    <div role="status">{!snapshot && !error ? "Loading run…" :
      error ? "" : form ? <span className={styles.sr}>{form.prompt}</span> :
      snapshot?.status === "stopped" ? "The controller reports that this run stopped. Check device state with the controller before handling plates." :
      snapshot?.status === "blocked" || snapshot?.status === "failed" ? "Contact the execution controller before proceeding." :
      snapshot?.status === "completed" ? "The run has ended." : "Waiting for the next operator prompt."}</div>
    {error && <p role="alert" className={styles.warning}>Run state unavailable. {error} Refresh to verify the current prompt.</p>}
    {form && <>
      {snapshot.source === "platform" && canRespond && <p>Your response will be submitted to the A15 controller for this run.</p>}
      {snapshot.source === "platform" && !canRespond && <p>Only the designated execution controller can answer this prompt. Give the controller this run ID and the form ID <code>{form.form_id}</code>.</p>}
      {snapshot.source === "replay" && <p>This recorded prompt is read-only.</p>}
      <Prompt key={form.form_id} form={form} send={send} runId={runId}
        disabled={Boolean(error) || !canRespond}/>
    </>}
    <button className={styles.secondary} type="button" disabled={reading || sending} onClick={() => void refresh()}>Refresh run</button>
  </>
}

export function Preview() {
  const [example, setExample] = useState(examples[0])
  const [reset, setReset] = useState(0)
  return <>
    <p>Local fixture · Practice answering a prompt. Answers stay in this page.</p>
    <label htmlFor="example">Example form </label>
    <select id="example" value={example.form_id} onChange={event => {
      setExample(examples.find(item => item.form_id === event.target.value)!)
    }}>
      {examples.map(item => <option key={item.form_id} value={item.form_id}>{item.form_id}</option>)}
    </select>
    <Prompt key={example.form_id + reset} form={example} preview send={async () => {}}/>
    <button type="button" className={styles.secondary} onClick={() => setReset(value => value + 1)}>Reset fixture</button>
  </>
}
