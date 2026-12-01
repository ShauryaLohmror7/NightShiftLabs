import { api } from "../../src/client/api"
import { wire } from "../../src/client/wire"
import baseline from "../../../contracts/v1/fixtures/WorkflowPlan.json"
import finding from "../../../contracts/v1/fixtures/ValidationResult.json"
import type { ValidationResult, WorkflowPlan } from "../../src/client/contracts.generated"

export type Review = {
  source: "Local fixture" | "Local mock" | "Platform simulation"
  versions: WorkflowPlan[]
  validation?: ValidationResult
}

function carrierExample(plan: WorkflowPlan, validation: ValidationResult): Review {
  const issue = validation.issues.find(i => i.rule_id === "state.carrier.unknown")
  const target = plan.actions.find(a => a.action_id === issue?.action_id)
  if (!target || !issue || validation.plan_version !== plan.plan_version) {
    throw new Error("The carrier fixture and its validation do not match.")
  }
  const guard = "check-occupancy"
  const correction: WorkflowPlan = {
    ...plan, plan_version: "v2", parent_version: plan.plan_version,
    reason: "Ask the operator about occupancy and retract only when the carrier is empty.",
    changed_action_ids: [guard, target.action_id], evidence_ids: [issue.source_ref],
    actions: [{
      action_id: guard, kind: "operator", operation: "confirm_occupancy",
      requirement_ids: target.requirement_ids, form: {
        prompt: "Is the reader carrier empty?",
        fields_schema: { type: "object", properties: { empty: { type: "boolean" } }, required: ["empty"] },
      },
    }, ...plan.actions.map(a => a === target ? { ...a, when: { action_id: guard, field: "empty", equals: true } } : a)],
  }
  return { source: "Local fixture", versions: [plan, correction], validation }
}

export const bundledExample = carrierExample(wire("WorkflowPlan")(baseline), wire("ValidationResult")(finding))

export async function loadReview(experiment: string | null): Promise<Review> {
  if (experiment === null) {
    const [plan, result] = await Promise.all([api.fixture("WorkflowPlan"), api.fixture("ValidationResult")])
    return carrierExample(plan, result)
  }
  const [record, versions] = await Promise.all([api.experiment(experiment), api.versions(experiment)])
  if (record.experiment_id !== experiment || versions.some(p => p.experiment_id !== experiment)) {
    throw new Error("The service returned a different experiment.")
  }
  if (new Set(versions.map(p => p.plan_version)).size !== versions.length) throw new Error("Duplicate plan version.")
  return { source: record.mode === "local_mock" ? "Local mock" : "Platform simulation", versions }
}

export async function checkVersion(plan: WorkflowPlan) {
  const result = await api.validate(plan.experiment_id, plan.plan_version)
  if (result.plan_version !== plan.plan_version) throw new Error("Validation returned a different plan version.")
  return result
}

export async function revise(plan: WorkflowPlan, reason: string) {
  const child = await api.plan(plan.experiment_id, { parent_version: plan.plan_version, reason: reason.trim() })
  if (child.experiment_id !== plan.experiment_id || child.parent_version !== plan.plan_version ||
      child.plan_version === plan.plan_version) throw new Error("The service returned an unrelated revision.")
  return child
}
