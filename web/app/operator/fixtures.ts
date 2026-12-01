import type { PendingForm } from "../../src/client/api"

// Standalone examples of pending snapshots, sourced from challenges/level-{2,5}-*.md.
// Workflow branching and the next pending form belong to the backend.
export const examples: PendingForm[] = [
  {
    form_id: "read-request",
    prompt: "Enter the plate barcode, your initials and the requested read mode.",
    fields_schema: {
      type: "object", description: "Check the plate on the bench and report whether its lid is off.",
      properties: {
        barcode: { type: "string", title: "Plate barcode" },
        initials: { type: "string", title: "Operator initials" },
        read_mode: { type: "string", title: "Read mode", enum: ["full plate", "columns 1-6"] },
        lid_removed: { type: "boolean", title: "Is the lid off?" },
      },
      required: ["barcode", "initials", "read_mode", "lid_removed"],
    },
  },
  {
    form_id: "weigh-plates",
    prompt: "Weigh the sample plate and counterweight. Enter both readings from the balance.",
    fields_schema: {
      type: "object",
      properties: {
        barcode: { type: "string", title: "Sample plate barcode" },
        sample_plate_g: { type: "number", title: "Sample plate (g)" },
        counterweight_g: { type: "number", title: "Counterweight (g)" },
      },
      required: ["barcode", "sample_plate_g", "counterweight_g"],
    },
  },
]
