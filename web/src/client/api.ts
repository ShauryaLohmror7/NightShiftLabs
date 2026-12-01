import { observe, type StreamStatus } from "./events"
import { request } from "./transport"
import { wire } from "./wire"
import type { ExecutionEvent, WireModels } from "./contracts.generated"

export type Mode = "local_mock" | "platform"
type Source = ExecutionEvent["source"]
const statuses = ["queued", "running", "awaiting_operator", "completed", "stopped", "failed", "blocked"] as const
export type RunStatus = typeof statuses[number]
export type PendingForm = { form_id: string; prompt: string; fields_schema: Record<string, unknown> }

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Expected an object")
  return value as Record<string, unknown>
}
function string(value: unknown): string {
  if (typeof value !== "string") throw new Error("Expected a text field")
  return value
}
function array(value: unknown): unknown[] {
  if (!Array.isArray(value)) throw new Error("Expected a list")
  return value
}
function oneOf<const T extends readonly string[]>(value: unknown, values: T): T[number] {
  if (typeof value !== "string" || !values.includes(value)) throw new Error("Unknown response value")
  return value
}
function experiment(value: unknown) {
  const x = object(value)
  return { experiment_id: string(x.experiment_id), protocol_text: string(x.protocol_text), mode: oneOf(x.mode, ["local_mock", "platform"]) }
}
function packageIdentity(value: unknown) {
  const x = object(value)
  return { experiment_id: string(x.experiment_id), plan_version: string(x.plan_version),
    slug: string(x.slug), revision: string(x.revision), team: string(x.team), device_set: string(x.device_set) }
}
export type ApprovedPackage = ReturnType<typeof packageIdentity>

function receipt(value: unknown) {
  const x = object(value)
  return { run_id: string(x.run_id), plan_version: string(x.plan_version), status: oneOf(x.status, statuses),
    source: oneOf(x.source, ["local_mock", "platform", "replay"]) as Source }
}
function snapshot(value: unknown) {
  const form = object(value).pending_form
  let pending_form: PendingForm | null = null
  if (form !== null) {
    const f = object(form)
    pending_form = { form_id: string(f.form_id), prompt: string(f.prompt), fields_schema: object(f.fields_schema) }
  }
  return { ...receipt(value), pending_form }
}
const exp = (id: string) => "/api/experiments/" + encodeURIComponent(id)
const run = (id: string) => "/api/runs/" + encodeURIComponent(id)
const post = (body: unknown, key?: string) => ({
  method: "POST" as const, body, headers: key ? { "Idempotency-Key": key } : undefined,
})

export const api = {
  platformPackages: () => request("/api/platform/packages", value => array(value).map(packageIdentity)),
  platformCapability: (id: string, version: string) => request(exp(id) + "/platform-capability?plan_version=" + encodeURIComponent(version), value => {
    const x = object(value)
    if (x.experiment_id !== id || x.plan_version !== version) throw Error("Controller returned a different experiment")
    const state = oneOf(x.state, ["read_only","authentication_required","not_approved","stale_version","unavailable","ready","wrong_mode"])
    const pkg = x.package == null ? null : packageIdentity(x.package)
    if (x.available !== (state === "ready") || (state === "ready" && (!pkg || pkg.experiment_id !== id || pkg.plan_version !== version))) {
      throw Error("Controller approval and package identity disagree")
    }
    return {state, package: pkg}
  }),
  platformRecording: (id: string) => request(run(id) + "/platform-recording", value => {
    const x = object(value)
    const level = x.level
    const platform_run_id = x.platform_run_id === null ? null : string(x.platform_run_id)
    if (x.run_id !== id || (level !== null && (typeof level !== "number" || !Number.isInteger(level) || level < 1 || level > 8 || !platform_run_id))) {
      throw Error("Controller recording identity is invalid")
    }
    return {platform_run_id,level}
  }),
  operatorCapability: (id: string) => request(run(id) + "/operator-capability", value => {
    const x = object(value)
    if (x.run_id !== id) throw Error("Controller returned a different run")
    return x.available === true && x.state === "ready" ? string(x.form_id) : null
  }),
  experiments: () => request("/api/experiments", value => array(value).map(item => {
    const x = object(item)
    return { experiment_id: string(x.experiment_id), title: string(x.title), mode: oneOf(x.mode, ["local_mock", "platform"]) }
  })),
  runs: (id: string) => request(exp(id) + "/runs", value => array(value).map(receipt)),
  runContext: (id: string) => request(run(id) + "/context", value => ({
    ...receipt(value), experiment_id: string(object(value).experiment_id),
  })),
  evaluationEvents: (id: string, evaluation: number) => request(exp(id) + "/evaluations/" + evaluation + "/events",
    value => array(value).map(wire("ExecutionEvent"))),
  evaluations: (id: string, version?: string) => request(exp(id) + "/evaluations" + (version ? "?plan_version=" + encodeURIComponent(version) : ""), value => array(value).map(item => {
    const x = object(item)
    if (typeof x.evaluation_id !== "number" || !Number.isSafeInteger(x.evaluation_id)) throw Error("Invalid evaluation identifier")
    return { evaluation_id: x.evaluation_id, experiment_id: string(x.experiment_id), plan_version: string(x.plan_version),
      kind: oneOf(x.kind, ["validation", "stress_test", "schedule"]), recorded_at: string(x.recorded_at), result: object(x.result) }
  })),
  fixture: <K extends keyof WireModels>(name: K) => request("/api/fixtures/" + name, wire(name)),
  createExperiment: (protocol_text: string, mode: Mode, key?:string) => request("/api/experiments", experiment, post({protocol_text,mode},key)),
  editProtocol: (id:string,protocol_text:string,mode:Mode,key:string) => request(exp(id)+"/edits",experiment,post({protocol_text,mode},key)),
  midnightProtocol: () => request("/api/demos/midnight-express", value=>{
    const row=object(value)
    return {protocol_text:string(row.protocol_text),protocol_sha256:string(row.protocol_sha256)}
  }),
  experiment: (id: string) => request(exp(id), value => {
    const spec = object(value).spec
    return { ...experiment(value), spec: spec === null ? null : wire("ExperimentSpec")(spec) }
  }),
  plan: (id: string, revision?: { parent_version: string; reason: string }) =>
    request(exp(id) + "/plan", wire("WorkflowPlan"), post(revision ?? {})),
  versions: (id: string) => request(exp(id) + "/versions", value => array(object(value).versions).map(wire("WorkflowPlan"))),
  validate: (id: string, plan_version: string) => request(exp(id) + "/validate", wire("ValidationResult"), post({ plan_version })),
  stressTest: (id: string, plan_version: string) => request(exp(id) + "/stress-test", value => {
    const x = object(value)
    return { plan_version: string(x.plan_version), source: oneOf(x.source, ["local_mock"]),
      scenarios: array(x.scenarios).map(item => {
        const s = object(item)
        return { scenario: wire("FaultScenario")(s.scenario), outcome: oneOf(s.outcome, ["passed", "failed", "blocked"]),
          evidence_ids: array(s.evidence_ids).map(string) }
      }) }
  }, post({ plan_version })),
  schedule: (id: string, version: string) => request(exp(id) + "/schedule?plan_version=" + encodeURIComponent(version), wire("Schedule")),
  execute: (id: string, plan_version: string, key: string) => request(exp(id) + "/execute", receipt, post({ plan_version }, key)),
  run: (id: string) => request(run(id), snapshot),
  respond: (id: string, form_id: string, answers: Record<string, unknown>, key: string) =>
    request(run(id) + "/operator-responses", snapshot, post({ form_id, answers }, key)),
  report: (id: string) => request(run(id) + "/report", wire("ExperimentResult")),
  events: (runId: string, after: number, onEvent: (event: ExecutionEvent) => void, onStatus: (state: StreamStatus) => void) =>
    observe({ runId, after, decode: wire("ExecutionEvent"), url: seq => run(runId) + "/events?after=" + seq,
      onEvent, onStatus, staleAfterMs: 45000 }),
}
