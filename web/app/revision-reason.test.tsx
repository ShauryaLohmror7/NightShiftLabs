import assert from "node:assert/strict"
import test from "node:test"
import { ApiError } from "../src/client/transport"
import { readRevisionReason } from "./revision-reason"

const submitted="Check the guard"
const parent="plan-original"
const issue={rule_id:"planning.revision_reason",severity:"error",expected:"Insert guard from issue state.carrier",actual:submitted,
  source_ref:parent,remediation:"Use the proposed reason"}
function response(overrides:Record<string,unknown>={},status=409) {
  return new ApiError(status,"Use the proposed reason",{code:issue.rule_id,message:"Use the proposed reason",issues:[{...issue,...overrides}]})
}

test("suggestions require the submitted note, matching parent, and typed revision-reason response",()=>{
  assert.deepEqual(readRevisionReason(response(),parent,submitted),{parent,submitted,suggested:issue.expected,rule:issue.rule_id})
  assert.equal(readRevisionReason(response(),parent,"A different note"),null)
  assert.equal(readRevisionReason(response(), "another-version",submitted),null)
  assert.equal(readRevisionReason(response({expected:{note:"Unexpected"}}),parent,submitted),null)
  assert.equal(readRevisionReason(response({rule_id:"other"}),parent,submitted),null)
  assert.equal(readRevisionReason(response({},422),parent,submitted),null)
})
