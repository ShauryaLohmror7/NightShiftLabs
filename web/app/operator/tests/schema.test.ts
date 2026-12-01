import assert from "node:assert/strict"
import test from "node:test"
import { examples } from "../fixtures.ts"
import { prepareForm, readAnswers } from "../schema.ts"

function answers(schema: Record<string, unknown>, values: Record<string, string>) {
  const data = new FormData()
  for (const [key, value] of Object.entries(values)) data.set(key, value)
  return { ...readAnswers(prepareForm(schema), data) }
}

test("Level 2 passes an observed imbalance and the exact barcode to the workflow", () => {
  const schema = examples[1].fields_schema
  const values = { barcode: "0027", sample_plate_g: "92.4", counterweight_g: "88.9" }
  assert.deepEqual(answers(schema, values), { barcode: "0027", sample_plate_g: 92.4, counterweight_g: 88.9 })
  for (const invalid of ["", " ", "NaN", "1e999", "11g", "0x20"]) {
    assert.throws(() => answers(schema, { ...values, sample_plate_g: invalid }))
  }
})

test("Level 5 preserves explicit false and dropdown values and rejects incomplete requests", () => {
  const schema = examples[0].fields_schema
  const values = { barcode: "0045", initials: "KS", read_mode: "columns 1-6", lid_removed: "false" }
  assert.deepEqual(answers(schema, values), { ...values, lid_removed: false })
  for (const invalid of [{ lid_removed: "" }, { lid_removed: "on" }, { initials: " " }, { read_mode: "half" }]) {
    assert.throws(() => answers(schema, { ...values, ...invalid }))
  }
})

test("RunInput enum references retain titles and original schema constraints", () => {
  const schema = { type: "object", $defs: { Modes: { enum: ["A", "B"], type: "string" } },
    properties: { mode: { title: "Read selection", allOf: [{ $ref: "#/$defs/Modes" }] },
      samples: { type: "integer", minimum: 1, maximum: 3 }, tag: { type: "string", pattern: "^P[0-9]+$" } },
    required: ["mode"] }
  const { fields } = prepareForm(schema)
  assert.deepEqual(fields[0].choices, ["A", "B"])
  assert.equal(fields[0].label, "Read selection")
  assert.deepEqual(answers(schema, { mode: "B" }), { mode: "B" })
  const invalidAnswers: Record<string, string>[] = [{ samples: "1.5" }, { samples: "4" }, { tag: "wrong" }]
  for (const invalid of invalidAnswers) {
    assert.throws(() => answers(schema, { mode: "A", ...invalid }))
  }
})

test("unsupported forms and unresolved references cannot become empty confirmations", () => {
  for (const schema of [{}, { type: "object", properties: { detail: { type: "object" } } },
    { type: "object", properties: {}, required: ["missing"] },
    { type: "object", properties: { barcode: { $ref: "unavailable.json" } } }]) {
    assert.throws(() => prepareForm(schema))
  }
})
