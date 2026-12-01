"use client"

import { useEffect, useRef, useState } from "react"
import { request } from "../../src/client/transport"
import { jointSeries, type JointIdentity } from "./joint-sessions"

type Publication = ReturnType<typeof jointSeries>
export function useJointSessions(id: JointIdentity | undefined, live: boolean) {
  const identity = id ? JSON.stringify(id) : ""
  const [result, setResult] = useState<{ identity: string; data?: Publication; failed: boolean; wall: number }>()
  const fingerprint = useRef("")
  useEffect(() => {
    if (!identity) return
    const scope = JSON.parse(identity) as JointIdentity
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const path = "/api/workcell/runs/" + encodeURIComponent(scope.platform_run_id) + "/joint-positions"
        const next = await request(path, raw => jointSeries(raw, scope), { signal: controller.signal })
        if (controller.signal.aborted) return
        const signature = JSON.stringify(next)
        const same = fingerprint.current === signature
        fingerprint.current = signature
        setResult(previous => ({ identity, data: same && previous?.identity === identity && previous.data ? previous.data : next,
          failed: false, wall: Date.now() }))
      } catch {
        if (!controller.signal.aborted) setResult(previous => ({ identity, data: previous?.identity === identity ? previous.data : undefined,
          failed: true, wall: Date.now() }))
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(read, live ? 1000 : 15000)
      }
    }
    void read()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [identity,live])
  const bound = result?.identity === identity ? result : undefined
  const received = bound?.data?.samples.at(-1)?.time
  const [expiry, setExpiry] = useState(0)
  useEffect(() => {
    if (!live || received === undefined) return
    const delay = received + 3000 - Date.now()
    if (delay < 0 || delay > 3000) return
    const timer = setTimeout(() => setExpiry(Date.now()), delay + 1)
    return () => clearTimeout(timer)
  }, [live, received])
  return bound && { ...bound, wall: Math.max(bound.wall,expiry) }
}
