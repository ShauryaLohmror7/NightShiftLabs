import type { ExecutionEvent, JsonValue, LabState } from "../client/contracts.generated"
import { wire } from "../client/wire"

export type Evidence = { eventId: string; evidenceIds: readonly string[]; atMs: number; sequence: number }
export type Activity = {
  startEventId: string
  sequence: number
  plateId: string
  actionId: string
  deviceId: string | null
  mover: string
  from: string | null
  to: string | null
  atMs: number
}

export type Operation = {
  startEventId: string
  deviceId: string
  operation: string
  actionId: string | null
  atMs: number
}

export type PlacementReceipt = {
  plateId: string
  from: string
  to: string
  mover: string | null
  actionId: string | null
  deviceId: string | null
  evidence: Evidence
}

export function selectInstrumentOperation(event: ExecutionEvent) {
  const { kind, payload } = event
  if (kind !== "instrument.operation.started" && kind !== "instrument.operation.completed"
      && kind !== "instrument.operation.interrupted") return null
  if (!hasText(event.device_id) || !hasText(payload.operation)) return null
  const atMs = Date.parse(event.timestamp)
  if (!Number.isFinite(atMs)) return null
  const duration = payload.duration_s
  return {
    kind, eventId: event.event_id, atMs, deviceId: event.device_id, actionId: event.action_id ?? null,
    operation: payload.operation, durationSeconds: typeof duration === "number" && Number.isFinite(duration)
      && duration >= 0 ? duration : null,
  }
}

type ObservationPatch = {
  evidence: Evidence
  connection: LabState["connection"]
  replace: boolean
  locations: LabState["plate_locations"]
  resources: LabState["resource_states"]
  started?: Activity
  finished?: string
  placedAtMs?: number
  receipt?: PlacementReceipt
  operation?: Operation
  inventory?: boolean
  incremental?: boolean
  uncertainPlate?: string
}

const readSnapshot = wire("LabState")
const enrichedKinds = new Set([
  "workcell.reconciled", "workcell.transfer.started", "workcell.transfer.completed",
  "workcell.resources.observed", "workcell.transfer.uncertain",
])

function isObject(value: JsonValue | undefined): value is Record<string, JsonValue> {
  return value !== undefined && value !== null && typeof value === "object" && !Array.isArray(value)
}

function hasText(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0
}

export function describeWorkcellEvent(event: ExecutionEvent): string {
  switch (event.kind) {
    case "operator.setup.confirmed": return "Operator setup confirmed"
    case "workcell.inventory.confirmed": return "Plate inventory confirmed"
    case "workcell.inventory.completed": return "Plate inventory completed"
    case "device.operation.completed": return "Phase operation receipt"
    case "temperature.observed": return "Temperature measurement"
    case "lab_state.observed": return "Workcell observation"
    case "workcell.reconciled": return "Inventory reconciliation"
    case "workcell.resources.observed": return "Instrument observation"
    case "workcell.transfer.started": return "Transfer reservation"
    case "workcell.transfer.completed": return "Transfer completion"
    case "workcell.transfer.uncertain": return "Transfer outcome unknown"
    case "operator_barcode": return "Operator barcode observation"
    case "operator.prompt_logged": return "Operator prompt"
    case "reader_measurement": case "instrument.measurement": return "Instrument measurement"
    case "instrument.operation.started": return "Instrument operation started"
    case "instrument.operation.completed": return "Instrument operation completed"
    case "instrument.operation.interrupted": return "Instrument operation interrupted"
    case "plate.location.observed": return "Plate placement observation"
    case "plate.location.uncertain": return "Plate location unknown"
    case "resume_intent": return "Operator response submitted"
    case "resumed": return "Workflow resumed"
    case "action.requested": return "Command intent"
    default: return event.kind
  }
}

// A01's structured emitter records sparse observations. A15/B03 supply the
// canonical run envelope. Never decode a raw log line or its free-text message.
function readInstrumentEvent(event: ExecutionEvent): ObservationPatch | null {
  const { kind, payload } = event
  const atMs = Date.parse(event.timestamp)
  const patch: ObservationPatch = {
    evidence: { atMs, eventId: event.event_id, sequence: event.sequence, evidenceIds: [event.event_id] },
    connection: "connected", replace: false, incremental: true, locations: {}, resources: {},
  }
  switch (kind) {
    case "operator.setup.confirmed":
    case "workcell.inventory.confirmed":
    case "workcell.inventory.completed": {
      const inventory = kind === "operator.setup.confirmed" ? payload.placements : payload.plate_locations
      if (!isObject(inventory) || !Object.keys(inventory).length) throw new Error("Missing inventory placements")
      patch.locations = Object.fromEntries(Object.entries(inventory).map(([plate, location]) => {
        if (!hasText(plate) || !(location === null || hasText(location))) throw new Error("Invalid inventory placement")
        return [plate, location]
      }))
      patch.inventory = true
      patch.resources = { ...(isObject(payload.resource_states) ? payload.resource_states : {}),
        ...(isObject(payload.resources) ? payload.resources : {}) }
      break
    }
    case "action.requested": {
      if (payload.emitted_kind !== "workcell.transfer.started" || !hasText(payload.mover) ||
          !hasText(event.plate_id) || !hasText(event.action_id)) return null
      patch.started = { startEventId: event.event_id, sequence: event.sequence, atMs, plateId: event.plate_id,
        mover: payload.mover, actionId: event.action_id, deviceId: event.device_id ?? null,
        from: hasText(payload.from) ? payload.from : null, to: hasText(payload.to) ? payload.to : null }
      break
    }
    case "temperature.observed":
      if (event.device_id !== "hettich" || typeof payload.celsius !== "number" || !Number.isFinite(payload.celsius)) return null
      patch.resources = { "hettich.temperature_celsius": payload.celsius }
      break
    case "instrument.operation.started":
    case "instrument.operation.completed":
    case "instrument.operation.interrupted": {
      const row = selectInstrumentOperation(event)
      if (!row) throw new Error("Missing instrument operation")
      patch.operation = {
        deviceId: row.deviceId, actionId: row.actionId, operation: row.operation, startEventId: row.eventId, atMs,
      }
      break
    }
    case "plate.location.observed":
    case "plate.location.uncertain":
      if (!hasText(event.plate_id) || !hasText(event.device_id) || !hasText(payload.from) || !hasText(payload.to)) {
        throw new Error("Missing placement evidence")
      }
      if (kind === "plate.location.observed") {
        patch.locations = { [event.plate_id]: payload.to }
        if (payload.emitted_kind === "workcell.transfer.completed" && isObject(payload.resources)) {
          patch.resources = payload.resources
        }
        patch.receipt = {
          plateId: event.plate_id, from: payload.from, to: payload.to, mover: hasText(payload.mover) ? payload.mover : null,
          deviceId: event.device_id, actionId: event.action_id ?? null, evidence: patch.evidence,
        }
      } else {
        patch.uncertainPlate = event.plate_id
        patch.locations = { [event.plate_id]: null }
        patch.resources = { "robot.pose": null, "robot.gripper": null, "robot.gripper_width_mm": null }
      }
      break
    case "workcell.resources.observed":
      if (Object.hasOwn(payload, "state")) return null // A08 projector envelope
      if (!hasText(event.device_id) || !isObject(payload.resources) || !Object.keys(payload.resources).length) {
        throw new Error("Missing instrument readings")
      }
      patch.resources = payload.resources
      break
    default: return null
  }
  if (!Number.isFinite(atMs)) throw new Error("Invalid observation time")
  return patch
}

// A08's state on each event is its post-event projection. Only a reconciliation or
// B03 snapshot re-observes the whole cell. A reservation carries earlier readings.
export function readObservation(event: ExecutionEvent, activities: ReadonlyMap<string, Activity>): ObservationPatch | null {
  const { kind, payload } = event
  const direct = readInstrumentEvent(event)
  if (direct) return direct
  const wholeSnapshot = kind === "lab_state.observed"
  if (!wholeSnapshot && !enrichedKinds.has(kind)) return null

  const snapshot = readSnapshot(wholeSnapshot ? payload : payload.state)
  const atMs = Date.parse(snapshot.timestamp)
  const ids = snapshot.evidence_ids
  if (snapshot.source !== event.source || !Number.isFinite(atMs) || atMs !== Date.parse(event.timestamp)
      || !ids.length || !ids.every(hasText) || (!wholeSnapshot && !ids.includes(event.event_id))) {
    throw new Error("Observation provenance mismatch")
  }
  const patch: ObservationPatch = {
    evidence: { atMs, eventId: event.event_id, sequence: event.sequence, evidenceIds: ids },
    connection: snapshot.connection, replace: wholeSnapshot || kind === "workcell.reconciled",
    locations: {}, resources: {},
  }
  if (kind === "workcell.transfer.uncertain" && snapshot.connection === "connected") {
    throw new Error("Uncertain transfer marked connected")
  }
  if (patch.replace || snapshot.connection !== "connected") {
    return { ...patch, locations: snapshot.plate_locations, resources: snapshot.resource_states }
  }

  if (kind === "workcell.resources.observed") {
    const updates = payload.resources
    if (!isObject(updates) || !Object.keys(updates).length) throw new Error("Missing resource observations")
    for (const [key, value] of Object.entries(updates)) {
      if (!Object.hasOwn(snapshot.resource_states, key)
          || JSON.stringify(snapshot.resource_states[key]) !== JSON.stringify(value)) {
        throw new Error("Resource observation disagrees with snapshot")
      }
    }
    patch.resources = updates
  } else if (kind === "workcell.transfer.started") {
    const { from, to, mover } = payload
    if (!hasText(event.plate_id) || !hasText(event.action_id) || !hasText(from) || !hasText(to)
        || !hasText(mover) || from === to || snapshot.plate_locations[event.plate_id] !== from) {
      throw new Error("Invalid transfer reservation")
    }
    patch.started = {
      startEventId: event.event_id, sequence: event.sequence, atMs, from, to, mover, plateId: event.plate_id,
      actionId: event.action_id, deviceId: event.device_id ?? null,
    }
  } else if (kind === "workcell.transfer.completed") {
    const { history, start_event_id: startId } = payload
    if (!hasText(startId) || !hasText(event.plate_id) || !hasText(event.action_id) || !isObject(history)
        || history.plate !== event.plate_id || !hasText(history.from) || !hasText(history.to)
        || history.from === history.to || !hasText(history.at) || snapshot.plate_locations[event.plate_id] !== history.to) {
      throw new Error("Invalid transfer completion")
    }
    const placedAt = Date.parse(history.at)
    const start = activities.get(startId)
    if (!Number.isFinite(placedAt) || placedAt > atMs || (start && (
      placedAt < start.atMs || start.from !== history.from || start.to !== history.to ||
      start.actionId !== event.action_id || start.deviceId !== (event.device_id ?? null) || start.plateId !== event.plate_id
    ))) throw new Error("Transfer completion disagrees with reservation")
    patch.finished = startId
    patch.placedAtMs = placedAt
    patch.locations = { [event.plate_id]: history.to }
    if (start?.mover === "robot") patch.resources = { "robot.pose": snapshot.resource_states["robot.pose"] ?? null }
  }
  return patch
}

const resourceTypes = new Map<string, string>([
  ["robot.gripper", "string"], ["robot.gripper_width_mm", "number"], ["robot.pose", "string"], ["robot.homed", "boolean"],
  ["reader.carrier", "string"], ["bioshake.clamp", "string"], ["bioshake.idle", "boolean"],
  ["bioshake.eco_mode", "boolean"], ["hettich.standstill", "boolean"], ["hettich.position", "number"], ["hettich.door", "string"],
  ["vspin.homed", "boolean"], ["vspin.initialized", "boolean"], ["vspin.standstill", "boolean"], ["vspin.loader", "string"],
  ["hettich.temperature_celsius", "number"], ["hettich.temperature_at", "string"], ["stx.target_co2_percent", "number"],
  ["stx.initialized", "boolean"], ["stx.handler", "string"],
])

export function instrumentFields(resources: LabState["resource_states"]) {
  return Object.entries(resources).filter(([key]) => resourceTypes.has(key)).map(([key, raw]) => {
    const type = resourceTypes.get(key)
    let value: string | number | boolean | null = null
    if (type === "string" && hasText(raw)) value = raw
    if (type === "boolean" && typeof raw === "boolean") value = raw
    if (type === "number" && typeof raw === "number" && Number.isFinite(raw)) value = raw
    return { key, value }
  })
}
