"use client"

import { useEffect, useState } from "react"
import { request } from "../../src/client/transport"
import styles from "./levels.module.css"

type Lookup = { service_id: string; status: "available" | "lookup_failed"; error_type?: string }
type Inventory = { source: "platform"; team_name: string; device_set: string; observed_at: string;
  devices: { display_name: string; services: Lookup[] }[] }

type PriorLookup = { observed_at: string; available: number; total: number;
  failures: { name: string; service_id: string; error_type: string }[] }
type Publication = { latest: Inventory | null; history: PriorLookup[] }

function clock(at: string) {
  return new Date(at).toISOString().replace("T", " ").slice(0, 19) + " UTC"
}
function decode(value: unknown): Publication {
  if (!value || typeof value !== "object" || !("inventory" in value)) throw Error("Invalid inventory")
  if (value.inventory === null) return { latest: null, history: [] }
  const doc = value.inventory as Inventory
  if (doc.source !== "platform" || !Array.isArray(doc.devices) || !Number.isFinite(Date.parse(doc.observed_at)) ||
      doc.devices.some(device => typeof device.display_name !== "string" || !Array.isArray(device.services) ||
        device.services.some(service => !["available", "lookup_failed"].includes(service.status)))) throw Error("Invalid inventory")
  const history: PriorLookup[] = "history" in value && Array.isArray(value.history) ? value.history : []
  if (history.some(row => !Number.isFinite(Date.parse(row.observed_at)) || !Number.isInteger(row.available) ||
      !Number.isInteger(row.total) || !Array.isArray(row.failures))) throw Error("Invalid inventory history")
  return { latest: doc, history }
}

export function ConnectorInventory({ revision }: { revision: number }) {
  const [publication, setPublication] = useState<Publication>()
  const inventory = publication?.latest
  const [error, setError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const latest = await request("/api/platform/inventory", decode, { signal: controller.signal })
        if (!controller.signal.aborted) { setPublication(latest); setError(false) }
      } catch {
        if (!controller.signal.aborted) setError(true)
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(read, 30_000)
      }
    }
    timer = setTimeout(read, 0)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [revision])

  const services = inventory?.devices.flatMap(device => device.services.map(service => ({ ...service, name: device.display_name }))) ?? []
  const failures = services.filter(service => service.status === "lookup_failed")
  return <section className={styles.inventory} aria-label="Assigned connector lookups">
    <div><p className="overline">Platform inventory</p><h2>Assigned connector lookups</h2></div>
    {error && <p role="alert">Could not refresh the published lookup record.{inventory && " Showing the last received observation."}</p>}
    {inventory ? <>
      <p>{inventory.team_name} · {inventory.device_set} · Observed <time dateTime={inventory.observed_at}>
        {clock(inventory.observed_at)}</time></p>
      <p><strong>{services.length - failures.length} of {services.length} service lookups succeeded.</strong>
        {failures.map(service => <span className={styles.failed} key={service.service_id}> {service.name} · {service.error_type ?? "Lookup failed"}</span>)}</p>
      <details><summary>Inspect {inventory.devices.length} assigned devices</summary>
        <p>These observations record service discovery. Instrument operations and plate locations appear in the experiment timeline.</p>
        <ul>{inventory.devices.map(device => <li key={device.display_name}><strong>{device.display_name}</strong>
          {device.services.length ? device.services.map(service => <div key={service.service_id}>
            {service.status === "available" ? "Lookup succeeded" : "Lookup failed · " + service.error_type} · <code>{service.service_id}</code>
          </div>) : <div>No service lookup recorded</div>}</li>)}</ul>
      </details>
      {!!publication?.history.length && <div className={styles.previous}>
        <h3>Earlier lookup observations</h3><ul>{publication.history.map(row => <li key={row.observed_at}>
          <time dateTime={row.observed_at}>{clock(row.observed_at)}</time> · {row.available} of {row.total} succeeded
          {row.failures.map(service => <span className={styles.failed} key={service.service_id}>
            {" · "}{service.name} · {service.error_type}</span>)}
        </li>)}</ul>
      </div>}</> : !error && <p>{inventory === null ? "Awaiting a published inventory observation." : "Loading inventory…"}</p>}
  </section>
}
