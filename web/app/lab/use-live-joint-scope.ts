"use client"

import { useEffect, useState } from "react"
import { api } from "../../src/client/api"
import { request } from "../../src/client/transport"
import type { JointIdentity } from "./joint-sessions"
import { decodeCapture } from "./recording"

export function useLiveJointScope(run: string, version?: string) {
  const [scope, setScope] = useState<JointIdentity>()
  useEffect(() => {
    if (!version) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      let terminal = false
      try {
        const link = await api.platformRecording(run)
        if (!link.platform_run_id || !link.level || controller.signal.aborted) return
        const remote = link.platform_run_id, level = String(link.level)
        const capture = await request("/api/levels/" + level + "/captures/" + encodeURIComponent(remote),
          raw => decodeCapture(raw, level, remote), { signal: controller.signal })
        if (controller.signal.aborted) return
        if (!capture.jointScope || capture.jointScope.controller_run_id !== run || capture.jointScope.plan_version !== version) {
          setScope(undefined)
          return
        }
        setScope(capture.jointScope)
        terminal = capture.jointScope.until !== undefined
      } catch {
        if (!controller.signal.aborted) setScope(undefined)
      } finally {
        if (!controller.signal.aborted && !terminal) timer = setTimeout(read, 5000)
      }
    }
    void read()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [run,version])
  return scope?.controller_run_id === run && scope.plan_version === version ? scope : undefined
}
