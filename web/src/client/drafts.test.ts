import assert from "node:assert/strict"
import test from "node:test"
import { MAX_PROTOCOL_BYTES, readProtocolFile } from "./drafts.ts"

test("imports unmodified UTF-8 protocol text and refuses empty, binary and oversized drafts", async () => {
  const protocol = "Read the reference plate.\n"
  assert.equal(await readProtocolFile(new File([protocol], "protocol.MD")), protocol)
  for (const [name, content] of [["p.csv", "1,2"], ["p.txt", "   "], ["p.md", "a\0b"], ["p.txt", "x".repeat(MAX_PROTOCOL_BYTES + 1)]]) {
    await assert.rejects(readProtocolFile(new File([content], name)))
  }
})
