"use client"
import { useEffect, useRef, useState } from "react"
import { DRAFT_KEY, MAX_PROTOCOL_BYTES, readProtocolFile } from "../../src/client/drafts"

export default function Studio() {
  const [protocol, setProtocol] = useState("")
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const editVersion = useRef(0)
  useEffect(() => {
    try { setProtocol(sessionStorage.getItem(DRAFT_KEY) ?? "") }
    catch { setNotice("Browser storage is unavailable. Keep a copy of your draft.") }
  }, [])

  function edit(value: string) {
    editVersion.current++
    setProtocol(value)
    setNotice("")
    setError("")
  }
  async function importFile(file?: File) {
    if (!file) return
    const version = ++editVersion.current
    try {
      const content = await readProtocolFile(file)
      if (version !== editVersion.current) return
      edit(content)
      setNotice(`Imported ${file.name}.`)
    } catch (reason) {
      if (version === editVersion.current) setError(reason instanceof Error ? reason.message : "Could not read the file.")
    }
  }

  return <section className="workspace"><p className="overline">Protocol preparation</p>
    <h1>Protocol studio</h1><p>Paste a protocol or import a plain-text file. Drafts stay in this browser tab.</p>
    <form onSubmit={event => {
      event.preventDefault()
      if (!protocol.trim() || new TextEncoder().encode(protocol).length > MAX_PROTOCOL_BYTES) {
        setError("Enter a protocol between 1 byte and 64 KiB."); return
      }
      try { sessionStorage.setItem(DRAFT_KEY, protocol); setError(""); setNotice("Draft saved in this tab.") }
      catch { setError("Unable to save this draft in browser storage.") }
    }}>
      <label htmlFor="source-file">Import protocol</label>{" "}
      <input id="source-file" type="file" accept=".txt,.md,text/plain,text/markdown" onChange={event => {
        void importFile(event.target.files?.[0]); event.target.value = ""
      }}/>
      <p><label htmlFor="protocol">Protocol text</label></p>
      <textarea id="protocol" rows={10} value={protocol} onChange={e => edit(e.target.value)} required/>
      <button type="submit">Save draft</button>
    </form>
    <p role="status">{notice}</p>{error && <p role="alert">{error}</p>}
  </section>
}
