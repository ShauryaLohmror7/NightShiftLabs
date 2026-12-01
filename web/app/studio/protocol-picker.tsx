"use client"

import { useEffect, useState } from "react"
import { errorMessage } from "./errors"
import { publishedOptions, type ProtocolOption } from "./published-protocols"

export function ProtocolPicker({ selected, onSelect }: {
  selected?: ProtocolOption
  onSelect: (option?: ProtocolOption) => void
}) {
  const [options, setOptions] = useState<ProtocolOption[]>([])
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    publishedOptions(controller.signal).then(result => {
      if (!controller.signal.aborted) setOptions(result)
    }).catch(cause => {
      if (!controller.signal.aborted) setError(errorMessage(cause))
    })
    return () => controller.abort()
  }, [attempt])

  const entries = !options.length && selected ? [selected] : options
  return <div className="studio-picker">
    <label htmlFor="protocol-source">Protocol source</label>
    <select id="protocol-source" value={selected?.level ?? ""} disabled={!entries.length}
      onChange={event => onSelect(entries.find(option => option.level === Number(event.target.value)))}>
      <option value="">Custom text or file</option>
      {entries.map(option => <option key={option.level} value={option.level}>
        Level {option.level} · {option.title}
      </option>)}
    </select>
    {error ? <div>
      <p role="alert">{error}</p>
      <button type="button" className="studio-secondary" onClick={() => {
        setError("")
        setAttempt(count => count + 1)
      }}>Retry catalog</button>
    </div> : !options.length && <p role="status">Loading published protocols…</p>}
  </div>
}
