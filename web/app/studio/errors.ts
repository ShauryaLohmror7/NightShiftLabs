import { ApiError } from "../../src/client/transport"
import { wire } from "../../src/client/wire"

export function errorMessage(cause: unknown): string {
  if (cause instanceof ApiError && cause.body) {
    try {
      const error = wire("ErrorEnvelope")(cause.body)
      return [error.message, ...(error.issues ?? []).map(issue => issue.remediation)].join(" ")
    } catch {
      return cause.message
    }
  }
  return cause instanceof Error ? cause.message : "The request could not be completed."
}
