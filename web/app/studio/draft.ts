import { DRAFT_KEY } from "../../src/client/drafts"
import { isPublishedProtocol, type PublishedProtocol } from "./published-protocols"

export type Draft = { custom: string; source?: PublishedProtocol; copy?: string }
const key = "nightshift.protocol.draft.v2"

export function storedDraft(): string | null {
  try {
    return sessionStorage.getItem(key) ?? JSON.stringify({ custom: sessionStorage.getItem(DRAFT_KEY) ?? "" })
  } catch {
    return null
  }
}

export function restoreDraft(saved: string | null): Draft {
  if (saved) {
    try {
      const value = JSON.parse(saved)
      if (typeof value?.custom === "string") {
        if (isPublishedProtocol(value.source) && (value.copy === undefined || typeof value.copy === "string")) {
          return { custom: value.custom, source: value.source, copy: value.copy }
        }
        return { custom: value.custom }
      }
    } catch { /* An unreadable browser draft can be replaced by a new one. */ }
  }
  return { custom: "" }
}

export function saveDraft(draft: Draft) {
  sessionStorage.setItem(key, JSON.stringify(draft))
}
