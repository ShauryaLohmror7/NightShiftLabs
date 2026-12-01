import type { ExecutionEvent, ExperimentResult, ExperimentSpec, Schedule, ValidationResult, WorkflowPlan } from "./contracts.generated"
import { request } from "./transport"
import type { StressReport } from "../../app/chaos/scenarios"

export type PracticeEntry = { practice_run_id: string; title: string; provider: string; instrument_source: "local_mock" }
type Run = { run_id: string; plan_version: string; status: string; events: ExecutionEvent[] }
type Decision = { action_id: string; failure: string; response: string; reason: string; operator_prompt: string | null; evidence_ids: string[] }
export type Practice = PracticeEntry & {
  spec: ExperimentSpec; plans: WorkflowPlan[]; origins: { plan_version: string; origin: string; response_id: string | null }[]
  validations: { scheduled: boolean; result: ValidationResult }[]
  receipts: {stage:string; at:string; response_id:string; response_model:string; response_status:string; input_tokens:number; output_tokens:number}[]
  metrics: { tokens_used:number; repairs:number; elapsed_s:number }
  stages: { sequence:number; kind:string; source:string; timestamp:string; sha256:string }[]
  rehearsal: Run; execution: Run; report: ExperimentResult; stress: StressReport; trial_events: ExecutionEvent[]
  recovery: Decision[]; fault_verification: string; schedule: Schedule; makespans: { measured_makespan_s:number|null }
}
function entry(v: unknown): v is PracticeEntry {
  return !!v && typeof v === "object" && "practice_run_id" in v && typeof v.practice_run_id === "string" &&
    "title" in v && typeof v.title === "string" && "provider" in v && v.provider === "OpenAI Responses API" &&
    "instrument_source" in v && v.instrument_source === "local_mock"
}
export const practices = (signal: AbortSignal) => request("/api/practices", value => {
  if (!Array.isArray(value) || !value.every(entry)) throw Error("Invalid practice index.")
  return value
}, { signal })
export const readPractice = (id: string, signal: AbortSignal) => request("/api/practices/"+encodeURIComponent(id), value => {
  if (!entry(value) || value.practice_run_id !== id || !("spec" in value) ||
      !("plans" in value) || !Array.isArray(value.plans) || !value.plans.length || !("report" in value)) {
    throw Error("The requested practice recording is unavailable.")
  }
  return value as Practice
}, { signal })
