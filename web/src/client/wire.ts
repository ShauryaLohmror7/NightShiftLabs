import Ajv2020 from "ajv/dist/2020"
import addFormats from "ajv-formats"
import catalog from "../../../contracts/v1/schema.json"
import type { WireModels } from "./contracts.generated"

const schemas = new Ajv2020({ allErrors: false, strict: false })
addFormats(schemas)
const catalogId = "urn:nightshift:contracts:v1"
schemas.addSchema(catalog, catalogId)

export function isModelName(value: unknown): value is keyof WireModels {
  return typeof value === "string" && Object.hasOwn(catalog.$defs, value)
}

export function wire<K extends keyof WireModels>(name: K) {
  return (value: unknown): WireModels[K] => {
    const validate = schemas.getSchema<WireModels[K]>(catalogId + "#/$defs/" + name)
    if (!validate || !validate(value)) throw new Error("Invalid " + name + " response")
    return value as WireModels[K]
  }
}
