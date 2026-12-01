"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useRef, useState } from "react"
import { api } from "../../src/client/api"
import styles from "../workspace-nav.module.css"

const messages = {
  read_only: "This preview receives published platform runs. A15 owns the execution queue.",
  authentication_required: "Sign in on the controller host to access approved packages.",
  not_approved: "The controller has no current approval for this experiment and revision.",
  stale_version: "The selected revision is absent from the controller.",
  unavailable: "The controller could not verify the package. Retry the check to refresh its state.",
  wrong_mode: "The selected experiment belongs to local execution.",
}

export function ControllerLaunch({ experiment, version }: {experiment: string; version: string}) {
  const router = useRouter()
  const [capability, setCapability] = useState<Awaited<ReturnType<typeof api.platformCapability>>>()
  const [failure,setFailure] = useState("")
  const [busy,setBusy] = useState(false)
  const [attempt,setAttempt] = useState(0)
  const pending = useRef(false)
  const alive = useRef(true)
  const key = useRef("")
  useEffect(() => {
    alive.current = true
    let current = true
    async function check() {
      const pin = version || (await api.versions(experiment)).at(-1)?.plan_version
      if (!pin) throw Error("Create or select a reviewed plan version first.")
      const response = await api.platformCapability(experiment,pin)
      if (current) { setCapability(response); setFailure("") }
    }
    void check().catch(e => { if (current) setFailure(e instanceof Error ? e.message : "Controller unavailable.") })
    return () => {current = false; alive.current = false}
  }, [attempt,experiment,version])
  async function enqueue() {
    const pkg = capability?.package
    if (!pkg || capability?.state !== "ready" || pending.current) return
    pending.current = true
    setBusy(true)
    setFailure("")
    const slot = "nightshift.platform.offer/" + encodeURIComponent(experiment) + "/" + pkg.revision
    try {
      if (!key.current) {
        try { key.current = sessionStorage.getItem(slot) || "" } catch {}
        if (!key.current) key.current = crypto.randomUUID()
        try { sessionStorage.setItem(slot,key.current) } catch {}
      }
      const result = await api.execute(experiment,pkg.plan_version,key.current)
      if (result.source !== "platform" || result.plan_version !== pkg.plan_version) throw Error("The controller returned a different source or plan version.")
      if (alive.current) router.push("/lab?" + new URLSearchParams({experiment,version:pkg.plan_version,run:result.run_id}))
    } catch (e) {
      if (alive.current) setFailure(e instanceof Error ? e.message : "The controller did not return a receipt.")
    } finally {pending.current = false; if (alive.current) setBusy(false)}
  }
  const pkg = capability?.state === "ready" ? capability.package : null
  return <section className={styles.controller} aria-label="Platform execution">
    <div><h2>Platform execution</h2>
      {pkg ? <><p><strong>{pkg.slug}</strong> · {pkg.team} · {pkg.device_set}</p>
        <p>Approved package <code title={pkg.revision}>{pkg.revision.slice(0,12)}</code> · Plan <code>{pkg.plan_version}</code></p></>
        : <p>{capability && capability.state !== "ready" ? messages[capability.state] : !failure && "Checking controller approval…"}</p>}
      {failure && <p role="alert">{failure}</p>}</div>
    {pkg ? <button type="button" disabled={busy} onClick={enqueue}>{busy ? "Requesting receipt…" : "Queue approved platform run"}</button>
      : <><Link href="/levels">Inspect platform runs</Link><button type="button" onClick={()=>setAttempt(a=>a+1)}>Recheck access</button></>}
  </section>
}
