"use client"

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react"
import Link from "next/link"
import { api } from "../../src/client/api"
import { MAX_PROTOCOL_BYTES, readProtocolFile } from "../../src/client/drafts"
import { restoreDraft, saveDraft, storedDraft, type Draft } from "./draft"
import { errorMessage } from "./errors"
import { FixturePreview } from "./fixture-preview"
import { SourcePreview } from "./source-preview"
import { ProtocolPicker } from "./protocol-picker"
import { publishedProtocol, type ProtocolOption } from "./published-protocols"

function invalidProtocol(text: string) {
  if (!text.trim()) return "Enter protocol text before submitting."
  if (text.includes("\0")) return "Remove the null character from the protocol text."
  if (new TextEncoder().encode(text).length > MAX_PROTOCOL_BYTES) return "The protocol exceeds the 64 KiB limit."
  return ""
}

function subscribeToStorage(notify: () => void) {
  window.addEventListener("storage", notify)
  return () => window.removeEventListener("storage", notify)
}

export function Intake({ onCreated }: { onCreated: (id: string, level?: number) => void }) {
  const saved = useSyncExternalStore(subscribeToStorage, storedDraft, () => "")
  const restored = useMemo(() => restoreDraft(saved), [saved])
  const [edited, setDraft] = useState<Draft>()
  const draft = edited ?? restored
  const { custom, source, copy } = draft
  const protocol = source ? copy ?? source.protocol_text : custom
  const editedCopy = !!source && protocol !== source.protocol_text
  const [failedImport, setFailedImport] = useState<ProtocolOption>()
  const [busy, setBusy] = useState("")
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const [inputError, setInputError] = useState(false)
  const [retrySubmit, setRetrySubmit] = useState(false)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const active = useRef(true)
  const submitting = useRef(false)
  const submissionKey=useRef<{text:string;key:string} | null>(null)

  useEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  function clearFeedback() {
    setNotice("")
    setError("")
    setInputError(false)
    setRetrySubmit(false)
    setFailedImport(undefined)
  }

  function edit(value: string) {
    clearFeedback()
    setDraft(source ? { ...draft, copy: value } : { custom: value })
  }

  async function selectSource(option?: ProtocolOption) {
    clearFeedback()
    if (!option) {
      setDraft({ custom })
      return
    }
    setBusy("Loading " + option.title + "…")
    try {
      const document = await publishedProtocol(option)
      const message = invalidProtocol(document.protocol_text)
      if (message) throw new Error(message)
      setDraft({ custom, source: document })
    } catch (cause) {
      setError("Could not import " + option.title + ". " + errorMessage(cause))
      setFailedImport(option)
    } finally {
      setBusy("")
    }
  }

  async function importFile(file?: File) {
    if (!file) return
    setBusy("Reading file…")
    clearFeedback()
    try {
      const text = await readProtocolFile(file)
      setDraft({ custom: text })
      setNotice(`Imported ${file.name}.`)
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy("")
    }
  }

  function valid() {
    setFailedImport(undefined)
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
      saveDraft(draft)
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
      if(submissionKey.current?.text!==protocol)submissionKey.current={text:protocol,key:crypto.randomUUID()}
      const receipt = await api.createExperiment(protocol, "local_mock",submissionKey.current.key)
      if (active.current) onCreated(receipt.experiment_id, editedCopy ? undefined : source?.level)
    } catch (cause) {
      submitting.current = false
      setBusy("")
      setError(errorMessage(cause))
      setRetrySubmit(true)
    }
  }

  return <>
    <Link className="studio-feature" href="/studio?demo=midnight-express"><span>Featured custom protocol</span><strong>Midnight Express</strong><span>Open protocol →</span></Link>
    <p className="studio-lede">Choose a challenge or bring your own protocol to prepare a local experiment.</p>
    <div className={source ? "studio-columns" : "studio-compose"}>
      <form noValidate aria-busy={!!busy} onSubmit={event => { event.preventDefault(); void submit() }}>
        <fieldset disabled={!!busy}>
          <ProtocolPicker selected={source} onSelect={option => void selectSource(option)} />
          <label htmlFor="protocol">Protocol text</label>
          {source && <p className="studio-origin" role="status">
            {editedCopy ? "Edited copy" : "Published protocol"} · {source.filename}
          </p>}
          <textarea ref={textRef} id="protocol" placeholder="Enter your protocol, or select an official challenge above…" rows={7} value={protocol}
            aria-describedby={inputError ? "protocol-help intake-error" : "protocol-help"} aria-invalid={inputError}
            onChange={event => edit(event.target.value)} />
          <label className="studio-upload" htmlFor="source-file">Import protocol</label>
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
        {failedImport && <button className="studio-secondary" disabled={!!busy} type="button"
          onClick={() => void selectSource(failedImport)}>Retry protocol import</button>}
      </form>
      {source ? <SourcePreview text={protocol} title={source.title} edited={editedCopy}/> : <details className="studio-example"><summary>View example requirements</summary><FixturePreview /></details>}
    </div>
  </>
}
