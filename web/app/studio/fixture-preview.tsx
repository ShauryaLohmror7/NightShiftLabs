"use client"

import { useEffect, useState } from "react"
import fixture from "../../../contracts/v1/fixtures/ExperimentSpec.json"
import { api } from "../../src/client/api"
import { wire } from "../../src/client/wire"
import { errorMessage } from "./errors"
import { Requirements } from "./requirements"

const bundledSpec = wire("ExperimentSpec")(fixture)

export function FixturePreview() {
  const [spec, setSpec] = useState(bundledSpec)
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    api.fixture("ExperimentSpec").then(value => {
      if (current) setSpec(value)
    }).catch(cause => {
      if (current) setError(errorMessage(cause))
    })
    return () => { current = false }
  }, [attempt])

  return <aside aria-label="Example requirements">
    <h2>Example requirements</h2>
    <p className="studio-mode">Local fixture</p>
    <Requirements spec={spec} />
    {error && <div>
      <p role="status">Showing the bundled example. The fixture service reported {error}</p>
      <button type="button" className="studio-secondary" onClick={() => {
        setError("")
        setAttempt(count => count + 1)
      }}>Retry fixture</button>
    </div>}
  </aside>
}
