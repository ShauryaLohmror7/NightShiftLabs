"use client"

import { useId, useMemo, useRef, useState, type FormEvent } from "react"
import type { PendingForm } from "../../src/client/api"
import { ApiError } from "../../src/client/transport"
import { prepareForm, readAnswers, type Field } from "./schema"
import styles from "./operator.module.css"

export type SendAnswer = (answers: Record<string, unknown>, key: string) => Promise<void>

function Control({ field, id, confirmOnly }: { field: Field; id: string; confirmOnly: boolean }) {
  const hint = field.description ? id + "-hint" : undefined
  const options = field.choices ?? (field.kind === "boolean" ? [true, false] : null)
  return <div className={styles.field}>
    <label htmlFor={id}>{confirmOnly ? "I have completed the requested action" : field.label}
      {!field.required && !confirmOnly && <small> (optional)</small>}</label>
    {hint && <span id={hint}>{field.description}</span>}
    {confirmOnly
      ? <input type="checkbox" id={id} name={field.name} value="true" required aria-describedby={hint}/>
      : options
        ? <select id={id} name={field.name} required={field.required} defaultValue={field.initial ?? ""} aria-describedby={hint}>
          <option value="">Choose an answer</option>
          {options.map(value => <option key={String(value)} value={String(value)}>
            {typeof value === "boolean" ? (value ? "Yes" : "No") : String(value)}
          </option>)}
        </select>
        : <input id={id} name={field.name} type={field.kind === "string" ? "text" : "number"}
          required={field.required} step={field.kind === "integer" ? "1" : "any"}
          defaultValue={field.initial} aria-describedby={hint}/>}
  </div>
}

export function Prompt({ form, runId, send, disabled, preview = false }: {
  form: PendingForm; runId?: string; send: SendAnswer; disabled?: boolean; preview?: boolean
}) {
  const id = useId()
  const prepared = useMemo(() => {
    try { return prepareForm(form.fields_schema) }
    catch (error) { return error instanceof Error ? error : new Error("Unsupported form.") }
  }, [form.fields_schema])
  const [held, setHeld] = useState(false)
  const [phase, setPhase] = useState<"editing" | "sending" | "uncertain" | "stale" | "accepted">("editing")
  const [error, setError] = useState("")
  const sending = useRef(false)
  const attempt = useRef<{ answers: Record<string, unknown>; key: string } | null>(null)
  const alert = useRef<HTMLParagraphElement>(null)
  const holdButton = useRef<HTMLButtonElement>(null)
  const returnButton = useRef<HTMLButtonElement>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled || held || sending.current || prepared instanceof Error || phase === "accepted" || phase === "stale") return
    if (!attempt.current && !event.currentTarget.reportValidity()) return
    try {
      attempt.current ??= { answers: readAnswers(prepared, new FormData(event.currentTarget)), key: crypto.randomUUID() }
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Check the form answers.")
      requestAnimationFrame(() => alert.current?.focus())
      return
    }
    sending.current = true
    setPhase("sending")
    setError("")
    try {
      await send(attempt.current.answers, attempt.current.key)
      setPhase("accepted")
    } catch (issue) {
      const message = issue instanceof Error ? issue.message : "The service could not confirm receipt."
      if (issue instanceof ApiError && issue.status === 422) {
        attempt.current = null
        setPhase("editing")
        setError(message)
      } else if (issue instanceof ApiError && [403, 404, 409].includes(issue.status)) {
        setPhase("stale")
        setError(`${message} Refresh the run and check with the controller.`)
      } else {
        setPhase("uncertain")
        setError(`${message} Receipt is uncertain. Check the run before retrying the same response.`)
      }
    } finally {
      sending.current = false
    }
  }

  return <article className={styles.prompt} aria-labelledby={id}>
    <h2 id={id}>{form.prompt}</h2>
    {prepared instanceof Error ? <p role="alert">This form needs controller review. {prepared.message}</p> :
      <form onSubmit={submit} autoComplete="off">
        {prepared.description && prepared.description !== form.prompt && <p className={styles.instructions}>{prepared.description}</p>}
        <fieldset className={styles.fields} disabled={disabled || held || phase !== "editing"}>
          <legend className={styles.sr}>Operator response</legend>
          {prepared.fields.map((field, index) => <Control key={field.name} field={field} id={id + index}
            confirmOnly={prepared.fields.length === 1 && field.name === "confirmed" && field.kind === "boolean"}/>)}
        </fieldset>
        {error && <p ref={alert} tabIndex={-1} role="alert" className={styles.warning}>{error}</p>}
        <div role="status">{phase === "sending" ? "Sending response. Waiting for receipt…" :
          phase === "accepted" ? (preview ? "Fixture response validated locally." : "Response accepted.") : ""}</div>
        {!held && phase !== "accepted" && <button type="submit"
          disabled={disabled || phase === "sending" || phase === "stale"}>
          {phase === "uncertain" ? "Retry identical response" : preview ? "Check fixture response" : "Confirm and submit"}
        </button>}
      </form>}
    {phase !== "accepted" && <div className={styles.intervention}>
      {held ? <>
        <p role="status"><strong>Responses on hold in this console.</strong> Contact the execution controller
          {runId ? <> with run <code>{runId}</code> and form <code>{form.form_id}</code></> : " for assistance"}.
          {" "}A device stop requires confirmation from the controller.</p>
        <button type="button" ref={returnButton} onClick={() => {
          setHeld(false)
          requestAnimationFrame(() => holdButton.current?.focus())
        }}>Return to prompt</button>
      </> : <><p>Need to stop? Hold your response and contact the execution controller.</p>
        <button type="button" ref={holdButton} disabled={phase === "sending"} onClick={() => {
        setHeld(true)
        requestAnimationFrame(() => returnButton.current?.focus())
      }}>Hold response and escalate</button></>}
    </div>}
  </article>
}
