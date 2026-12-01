import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { jointAxes, type JointAxes, type JointSample } from "./joint-reading"

type Fields = Record<string, unknown>
const object = (v: unknown): v is Fields => v !== null && typeof v === "object" && !Array.isArray(v)
const identifier = (v: unknown): v is string => typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(v)
const label = (v: unknown): v is string => typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}$/.test(v)
function utc(v: unknown) {
  if (typeof v !== "string" || !/(?:Z|\+00:00)$/.test(v)) return NaN
  const fraction = /\.(\d+)(?:Z|\+00:00)$/.exec(v)?.[1] ?? ""
  return Date.parse(v) + Number("0." + (fraction.slice(3) || "0"))
}
export type JointIdentity = {
  platform_run_id: string; controller_run_id: string; experiment_id: string; plan_version: string;
  workflow_slug: string; team_name: string; device_set: string; start_event_id: string; from: number; until?: number
}

export function jointIdentity(raw: unknown, events: ExecutionEvent[]): JointIdentity | undefined {
  if (!object(raw) || raw.source !== "platform") return
  const receipts = events.filter(e => e.kind === "remote_identity" && e.source === "platform" &&
    (e.payload.receipt === "started" || e.payload.receipt === "attached"))
  if (receipts.length !== 1) return
  const first = receipts[0]
  const { platform_run_id, controller_run_id, experiment_id, plan_version, workflow_slug, team_name, device_set } = raw
  if (!(identifier(platform_run_id) && identifier(controller_run_id) && label(experiment_id) && label(plan_version) &&
      identifier(workflow_slug) && identifier(team_name) && identifier(device_set)) || !/^sim-(?:[1-9]|10)$/.test(device_set) ||
      first.run_id !== controller_run_id || first.plan_version !== plan_version || !identifier(first.event_id)) return
  const receipt = utc(first.timestamp)
  const from = Math.max(receipt, utc(raw.start_time))
  const until = raw.end_time == null ? undefined : utc(raw.end_time)
  if (!Number.isFinite(from) || until !== undefined && (!Number.isFinite(until) || until < from)) return
  return { platform_run_id, controller_run_id, experiment_id, plan_version, workflow_slug, team_name, device_set,
    start_event_id: first.event_id, from, until }
}

export function jointSeries(body: unknown, id: JointIdentity): { device: string; samples: JointSample[] } {
  const invalid = () => { throw Error("Measured PF400 session failed identity or sample validation") }
  if (!object(body) || !Array.isArray(body.sessions) || body.sessions.length > 128) throw Error("Invalid joint session collection")
  const samples: JointSample[] = []
  const device = "PF400 750 mm, extended reach, on rail - Sim " + id.device_set.slice(4)
  const seen = new Set<string>()
  let deviceBinding: string | undefined
  for (const session of body.sessions) {
    if (!object(session) || session.kind !== "pf400.joint_positions" || session.source !== "platform" ||
        ["platform_run_id", "controller_run_id", "experiment_id", "plan_version", "workflow_slug", "team_name", "device_set", "start_event_id"]
          .some(k => session[k] !== id[k as keyof JointIdentity]) || !object(session.device) || session.device.display_name !== device ||
        !identifier(session.device.id) || typeof session.device.service_id !== "string" || !/^[a-f0-9-]{36}$/.test(session.device.service_id) || !identifier(session.session_id) ||
        seen.has(session.session_id) || typeof session.status !== "string" ||
        !["observing","duration_limit","sample_limit","stream_closed","stale","invalid_sample","scope_lost","unavailable"].includes(session.status) ||
        session.stale_after_ms !== 3000 || !Array.isArray(session.samples) || session.samples.length > 1200) return invalid()
    const binding = session.device.id + "/" + session.device.service_id
    if (deviceBinding && deviceBinding !== binding) return invalid()
    deviceBinding = binding
    seen.add(session.session_id)
    const start = utc(session.started_at), end = utc(session.updated_at)
    if (!Number.isFinite(start) || !Number.isFinite(end) || end < start || typeof session.started_at !== "string") return invalid()
    const scope = {device:session.device.id, service:session.device.service_id, name:device, team:id.team_name, set:id.device_set,
      before:start, beforeUtc:session.started_at}
    let last = -Infinity, seq = 0
    let previousRail: JointSample["previousRail"]
    for (const sample of session.samples) {
      if (!object(sample) || !object(sample.joints) || typeof sample.sequence !== "number" || !Number.isSafeInteger(sample.sequence) ||
          sample.sequence <= seq || typeof sample.received_at !== "string" || sample.sensor_at !== null) return invalid()
      const time = utc(sample.received_at)
      if (!Number.isFinite(time) || time < start || time < id.from || time < last || time > end || (id.until !== undefined && time > id.until)) return invalid()
      const joints = sample.joints
      if (jointAxes.some(([axis]) => typeof joints[axis] !== "number" || !Number.isFinite(joints[axis]))) return invalid()
      seq = sample.sequence
      last = time
      samples.push({ axes: joints as JointAxes, time, utc: sample.received_at, sequence: seq, session: session.session_id, scope, previousRail,
        stoppedAt: session.status === "observing" ? undefined : end })
      previousRail = {value:(joints as JointAxes).rail,time}
    }
  }
  samples.sort((a,b) => a.time-b.time)
  for (let i=1; i<samples.length; i++) {
    if (samples[i].time === samples[i-1].time && jointAxes.some(([k]) => samples[i].axes[k] !== samples[i-1].axes[k])) return invalid()
  }
  return { samples, device }
}
