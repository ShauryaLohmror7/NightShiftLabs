export const DRAFT_KEY = "nightshift.protocol.draft.v1"
export const MAX_PROTOCOL_BYTES = 64 * 1024

export async function readProtocolFile(file: File): Promise<string> {
  if (!/\.(md|txt)$/i.test(file.name)) throw new Error("Choose a .txt or .md protocol.")
  if (file.size > MAX_PROTOCOL_BYTES) throw new Error("Choose a protocol smaller than 64 KiB.")
  const content = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer())
  if (content.includes("\0") || !content.trim()) throw new Error("The protocol must contain readable text.")
  return content
}
