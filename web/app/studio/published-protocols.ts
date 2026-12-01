import { request } from "../../src/client/transport"

export type ProtocolOption = { level: number; title: string }
export type PublishedProtocol = ProtocolOption & { filename: string; protocol_text: string }

function isProtocolOption(body: unknown): body is ProtocolOption {
  if (!body || typeof body !== "object" || !("level" in body) || !("title" in body)) return false
  return typeof body.level === "number" && Number.isInteger(body.level) && body.level >= 1 && body.level <= 7 &&
    typeof body.title === "string" && !!body.title.trim()
}

export function isPublishedProtocol(body: unknown): body is PublishedProtocol {
  return isProtocolOption(body) && "filename" in body && typeof body.filename === "string" &&
    "protocol_text" in body && typeof body.protocol_text === "string" && !!body.protocol_text.trim()
}

export function publishedOptions(signal: AbortSignal) {
  return request("/api/levels", body => {
    if (!body || typeof body !== "object" || !("levels" in body) || !Array.isArray(body.levels)) {
      throw new Error("The protocol catalog is unavailable.")
    }
    const options: ProtocolOption[] = []
    for (const row of body.levels) {
      // The eighth catalog entry describes the unseen challenge. It has no import endpoint.
      if (row?.level === 8) continue
      if (!isProtocolOption(row) || options.some(item => item.level === row.level)) {
        throw new Error("The protocol catalog contains an invalid entry.")
      }
      options.push({ level: row.level, title: row.title })
    }
    if (options.length !== 7) throw new Error("The published protocol catalog is incomplete.")
    return options.sort((a, b) => a.level - b.level)
  }, { signal })
}

export function publishedProtocol(option: ProtocolOption) {
  return request("/api/levels/" + option.level + "/protocol", (body): PublishedProtocol => {
    if (!isPublishedProtocol(body) || body.level !== option.level || body.title !== option.title) {
      throw new Error("The service returned an invalid protocol document.")
    }
    return { ...option, filename: body.filename, protocol_text: body.protocol_text }
  })
}
