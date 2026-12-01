import Ajv2020 from "ajv/dist/2020"
import addFormats from "ajv-formats"

type Schema = Record<string, unknown>
type Scalar = string | boolean | number

export type Field = {
  name: string
  label: string
  description?: string
  kind: "string" | "number" | "integer" | "boolean"
  choices?: Scalar[]
  required: boolean
  initial?: string
}

function record(value: unknown): value is Schema {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function resolveField(value: unknown, root: Schema): Schema {
  if (!record(value)) throw new Error("Invalid field definition.")
  // RunInput may wrap an Enum reference in allOf to attach a field title.
  const target = Array.isArray(value.allOf) && value.allOf.length === 1 ? value.allOf[0] : value
  const ref = record(target) ? target.$ref : undefined
  if (typeof ref !== "string") return value
  const parts = ref.split("/")
  if (parts.length !== 3 || parts[0] !== "#" || !["$defs", "definitions"].includes(parts[1])) {
    throw new Error("Unsupported field reference.")
  }
  const defs = root[parts[1]]
  const key = parts[2].replace(/~1/g, "/").replace(/~0/g, "~")
  if (!record(defs) || !Object.hasOwn(defs, key) || !record(defs[key])) throw new Error("Missing field definition.")
  return { ...defs[key], ...value }
}

export function prepareForm(schema: Schema) {
  if (schema.type !== "object" || !record(schema.properties)) throw new Error("Expected an object form with named fields.")
  const ajv = new Ajv2020({ allErrors: true, strict: false, ownProperties: true })
  addFormats(ajv)
  const validate = ajv.compile(schema)
  if ("$async" in validate) throw new Error("Asynchronous validation requires controller review.")
  const required: string[] = Array.isArray(schema.required) ? schema.required : []
  const properties = schema.properties
  if (required.some(name => !Object.hasOwn(properties, name))) throw new Error("A required field has no control.")
  const fields: Field[] = Object.entries(properties).map(([name, value]) => {
    const field = resolveField(value, schema)
    const choices = field.enum ?? (Object.hasOwn(field, "const") ? [field.const] : undefined)
    const kind = field.type ?? (Array.isArray(choices) ? typeof choices[0] : undefined)
    if (kind !== "string" && kind !== "number" && kind !== "integer" && kind !== "boolean") {
      throw new Error(`Unsupported field type for ${name}.`)
    }
    if (choices !== undefined && (!Array.isArray(choices) || !choices.length ||
      choices.some(choice => typeof choice !== (kind === "integer" ? "number" : kind)))) {
      throw new Error(`Unsupported choices for ${name}.`)
    }
    return {
      name, kind, choices, required: required.includes(name),
      label: typeof field.title === "string" ? field.title : name.replaceAll("_", " "),
      description: typeof field.description === "string" ? field.description : undefined,
      // Never assume an operator observation. Text and numeric SDK prefills remain editable.
      initial: kind !== "boolean" && (typeof field.default === "string" || typeof field.default === "number")
        ? String(field.default) : undefined,
    }
  })
  return { fields, validate, description: typeof schema.description === "string" ? schema.description : undefined }
}

export function readAnswers(form: ReturnType<typeof prepareForm>, data: FormData) {
  const answers: Record<string, Scalar> = Object.create(null)
  for (const field of form.fields) {
    const raw = data.get(field.name)
    if (raw === null || raw === "") {
      if (field.required) throw new Error(`Enter an answer for ${field.label}.`)
      continue
    }
    if (typeof raw !== "string") throw new Error(`Invalid answer for ${field.label}.`)
    if (field.kind === "boolean") {
      if (raw !== "true" && raw !== "false") throw new Error(`Choose Yes or No for ${field.label}.`)
      answers[field.name] = raw === "true"
    } else if (field.kind !== "string") {
      const number = Number(raw)
      if (!/^-?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(raw) || !Number.isFinite(number)) {
        throw new Error(`Enter a finite number for ${field.label}.`)
      }
      answers[field.name] = number
    } else {
      if (field.required && !raw.trim()) throw new Error(`Enter an answer for ${field.label}.`)
      answers[field.name] = raw
    }
  }
  if (!form.validate(answers)) {
    const problem = form.validate.errors?.[0]
    throw new Error(problem ? `${problem.instancePath.slice(1) || "Response"} ${problem.message}.` : "Check the form answers.")
  }
  return answers
}
