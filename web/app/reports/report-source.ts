import { api } from "../../src/client/api"
import { ApiError } from "../../src/client/transport"

export async function loadReport(run?: string) {
  const report = run ? await api.report(run) : await api.fixture("ExperimentResult")
  if (run && report.run_id !== run) throw new Error("The returned report belongs to a different run.")
  return report
}

export function reportError(reason: unknown, run?: string) {
  let heading = run ? "Report unavailable" : "Fixture unavailable"
  if (reason instanceof ApiError && run) {
    if (reason.status === 404) heading = "Run not found"
    if (reason.status === 409) heading = "Report pending"
  }
  return { heading, detail: reason instanceof Error ? reason.message : "Could not read the report." }
}
