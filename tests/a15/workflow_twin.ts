// Run against the checked-in B01 wire validator and replay reducer using an offline export.
import { readFileSync } from "node:fs"
import assert from "node:assert/strict"
import { wire } from "./web/src/client/wire"
import { createWorkcell, applyWorkcellEvent } from "./web/src/workcell"

const capture = JSON.parse(readFileSync(process.argv[2], "utf8"))
let state = createWorkcell(capture.run_id, "platform")
for (const raw of capture.events) {
  const event = wire("ExecutionEvent")(raw)
  state = applyWorkcellEvent(state, event)
  assert.notEqual(state.connection, "invalid")
  if (event.kind === "action.requested") {
    assert.equal(state.plates.get("P1")?.lastObserved, null)
  } else if (event.kind === "plate.location.observed") {
    assert.equal(state.placementReceipts.at(-1)?.to, "STX_C1_L1")
    assert.equal(state.plates.get("P1")?.lastObserved?.location, "STX_C1_L1")
  } else if (event.kind === "workcell.transfer.uncertain") {
    assert.equal(state.connection, "stale")
    assert.equal(state.plates.get("P1")?.samples.length, 0)
  }
}
assert.equal(state.sequence, capture.events.length)
assert.equal(state.placementReceipts.length, 1)
