import { api, type Mode } from "../../src/client/api"
import { wire } from "../../src/client/wire"
import type { Schedule, WorkflowPlan } from "../../src/client/contracts.generated"
import scheduleExample from "../../../contracts/v1/fixtures/Schedule.json"
import planExample from "../../../contracts/v1/fixtures/WorkflowPlan.json"
import { timeline } from "./timeline"

function snapshot(plan: WorkflowPlan, schedule: Schedule, mode: Mode, fixture: boolean) {
  return { plan, schedule, mode, fixture, chart: timeline(schedule, plan) }
}
export type Snapshot = ReturnType<typeof snapshot>

export const bundledFixture = snapshot(wire("WorkflowPlan")(planExample), wire("Schedule")(scheduleExample), "local_mock", true)

export async function loadSchedule(experimentId: string, version: string) {
  if (!experimentId) {
    if (version && version !== bundledFixture.plan.plan_version) throw new Error("A different plan revision requires an experiment ID.")
    const [plan, schedule] = await Promise.all([api.fixture("WorkflowPlan"), api.fixture("Schedule")])
    return snapshot(plan, schedule, "local_mock", true)
  }
  const [experiment, versions] = await Promise.all([api.experiment(experimentId), api.versions(experimentId)])
  const plan = version ? versions.find(item => item.plan_version === version) : versions.at(-1)
  if (!plan) throw new Error(version ? `Plan revision ${version} is unavailable.` : "This experiment has no plan revisions yet.")
  if (experiment.experiment_id !== experimentId || plan.experiment_id !== experimentId) {
    throw new Error("The returned records belong to a different experiment.")
  }
  return snapshot(plan, await api.schedule(experimentId, plan.plan_version), experiment.mode, false)
}
