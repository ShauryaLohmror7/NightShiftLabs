"use client"

import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { api } from "../../src/client/api"
import { DRAFT_KEY, MAX_PROTOCOL_BYTES, readProtocolFile } from "../../src/client/drafts"
import { errorMessage } from "./errors"
import { FixturePreview } from "./fixture-preview"

function invalidProtocol(text: string) {
  if (!text.trim()) return "Enter protocol text before submitting."
  if (text.includes("\0")) return "Remove the null character from the protocol text."
  if (new TextEncoder().encode(text).length > MAX_PROTOCOL_BYTES) return "The protocol exceeds the 64 KiB limit."
  return ""
}

function storedDraft() {
  try { return sessionStorage.getItem(DRAFT_KEY) ?? "" }
  catch { return null }
}

function subscribeToStorage(notify: () => void) {
  window.addEventListener("storage", notify)
  return () => window.removeEventListener("storage", notify)
}

export function Intake({ onCreated }: { onCreated: (id: string) => void }) {
  const saved = useSyncExternalStore(subscribeToStorage, storedDraft, () => "")
  const [edited, setProtocol] = useState<string>()
  const protocol = edited ?? saved ?? ""
  const [busy, setBusy] = useState("")
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const [inputError, setInputError] = useState(false)
  const [retrySubmit, setRetrySubmit] = useState(false)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const active = useRef(true)
  const submitting = useRef(false)

  useEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  function edit(value: string) {
    setProtocol(value)
    setNotice("")
    setError("")
    setInputError(false)
    setRetrySubmit(false)
  }

  async function importFile(file?: File) {
    if (!file) return
    setBusy("Reading file…")
    setError("")
    setNotice("")
    try {
      const text = await readProtocolFile(file)
      edit(text)
      setNotice(`Imported ${file.name}.`)
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy("")
    }
  }

  function valid() {
    const message = invalidProtocol(protocol)
    setInputError(!!message)
    setError(message)
    setNotice("")
    if (message) textRef.current?.focus()
    return !message
  }

  function save() {
    if (!valid()) return
    try {
      sessionStorage.setItem(DRAFT_KEY, protocol)
      setNotice("Draft saved in this tab.")
    } catch {
      setError("Browser storage is unavailable. Keep a copy of your draft.")
    }
  }

  async function submit() {
    if (submitting.current || busy || !valid()) return
    submitting.current = true
    setBusy("Submitting protocol…")
    try {
      const receipt = await api.createExperiment(protocol, "local_mock")
      if (active.current) onCreated(receipt.experiment_id)
    } catch (cause) {
      submitting.current = false
      setBusy("")
      setError(errorMessage(cause))
      setRetrySubmit(true)
    }
  }

  return <>
    <p className="studio-mode">Local mock</p>
    <p>Submit a protocol to review its requirements and prepare a plan.</p>
    <div className="studio-columns">
      <form noValidate onSubmit={event => { event.preventDefault(); void submit() }}>
        <fieldset disabled={!!busy}>
          <label htmlFor="protocol">Protocol text</label>
          <textarea ref={textRef} id="protocol" rows={10} value={protocol}
            aria-describedby={inputError ? "protocol-help intake-error" : "protocol-help"} aria-invalid={inputError}
            onChange={event => edit(event.target.value)} />
          <label htmlFor="source-file">Import protocol</label>
          <p id="protocol-help">Paste text above or choose a UTF-8 .txt or .md file, up to 64 KiB.</p>
          <input id="source-file" type="file" accept=".txt,.md,text/plain,text/markdown"
            onChange={event => {
              const file = event.target.files?.[0]
              event.target.value = ""
              void importFile(file)
            }} />
          <div className="studio-actions">
            <button type="submit">{retrySubmit ? "Retry submission" : "Submit protocol"}</button>
            <button className="studio-secondary" type="button" onClick={save}>Save draft in tab</button>
          </div>
        </fieldset>
        <p role="status">{busy || notice || (saved === null && "Browser storage is unavailable. Keep a copy of your draft.")}</p>
        {error && <p id="intake-error" role="alert">{error}</p>}
      </form>
      <FixturePreview />
    </div>
  </>
}
