"use client"
import { useEffect, useState } from "react"
import { Recording } from "./recording"
import { wire, isModelName } from "../../src/client/wire"
import { request } from "../../src/client/transport"

function decodeCatalog(value: unknown): string[] {
  if (!value || typeof value !== "object" || !("source" in value) || value.source !== "fixture" ||
      !("models" in value) || !Array.isArray(value.models) || !value.models.every(isModelName)) {
    throw new Error("The fixture catalog has an unexpected format.")
  }
  return value.models
}

export default function Demo() {
  const [models, setModels] = useState<string[]>([])
  const [selected, setSelected] = useState("")
  const [example, setExample] = useState<string>()
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setError("")
    setModels([])
    request("/api/fixtures", decodeCatalog, { signal: controller.signal }).then(names => {
      if (!controller.signal.aborted) { setModels(names); setSelected(names[0] ?? ""); if (!names.length) setError("The catalog has no published examples.") }
    }).catch(() => { if (!controller.signal.aborted) setError("The fixture catalog is unavailable. Check the local API and retry.") })
    return () => controller.abort()
  }, [attempt])
  useEffect(() => {
    if (!isModelName(selected)) return
    const controller = new AbortController()
    setExample(undefined)
    request("/api/fixtures/" + encodeURIComponent(selected), value => JSON.stringify(wire(selected)(value), null, 2), { signal: controller.signal })
      .then(text => { if (!controller.signal.aborted) setExample(text) })
      .catch(() => { if (!controller.signal.aborted) setError("This contract example could not be loaded.") })
    return () => controller.abort()
  }, [selected, attempt])

  return <section className="workspace"><p className="overline">Run evidence</p>
    <h1>Evidence desk</h1><Recording/><h2>Contract specimens</h2><p>Inspect the published examples used by the platform and its tests. Each specimen is fixture data.</p>
    {error ? <div role="alert"><p>{error}</p><button onClick={() => {setSelected(""); setAttempt(n => n + 1)}}>Retry</button></div> :
      models.length ? <><label htmlFor="model">Model </label><select id="model" value={selected} onChange={event => {
        setExample(undefined); setSelected(event.target.value)
      }}>{models.map(name => <option key={name}>{name}</option>)}</select>
      <pre aria-live="polite">{example ?? "Loading specimen…"}</pre></> : <p role="status">Loading catalog…</p>}
  </section>
}
