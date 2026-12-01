import * as selectors from "../../src/workcell"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { stationAnchor, type Group, type Point } from "./geometry"

// B10-motion-v2 adds these fields to the original selector. An older selector
// still supports plate/robot locations and leaves these evidence panels empty.
type Reading = { key: string; value: unknown; status: string; evidence?: { atMs: number } | null }
type Endpoint = { location: string; eventId: string; sequence: number }
export type Frame = Pick<ReturnType<typeof selectors.selectWorkcell>, "sequence" | "robot" | "plates" | "connection" | "snapshot"> & {
  robotInvalidatedAtMs?: number
  resources?: readonly Reading[]
  gripper?: Reading
  operations?: readonly { startEventId: string; deviceId: string; atMs: number; operation: string }[]
  activities?: readonly { startEventId: string; atMs: number; mover: string; plateId: string; from: string | null; to: string | null }[]
  placementReceipts?: readonly { plateId: string; from: string; to: string; mover: string | null; evidence: { sequence: number; eventId: string } }[]
  transfers?: readonly { plateId: string; from: Endpoint; to: Endpoint }[]
}
export type Arrow = { id: string; from: Point; to: Point }

export function transferArrows(frame?: Frame): Arrow[] {
  if (frame?.connection !== "connected") return []
  return (frame.transfers ?? []).flatMap(transfer => {
    if (transfer.to.sequence !== frame.sequence) return []
    const plate = frame.plates.find(p => p.id === transfer.plateId)
    if (plate?.status !== "observed" || plate.location !== transfer.to.location) return []
    const from = stationAnchor(transfer.from.location), to = stationAnchor(transfer.to.location)
    return from && to ? [{ id: JSON.stringify([transfer.plateId, transfer.to.eventId]), from, to }] : []
  })
}

const instrumentIds = new Map<string, Group>([
  ["bioshake", "shaker"], ["bioshake 3000-t elm", "shaker"],
  ["hettich", "hettich"], ["sbs 300 robotic", "hettich"],
  ["vspin", "vspin"], ["microplate centrifuge", "vspin"],
  ["reader", "reader"], ["infinite 200 pro", "reader"],
  ["stx", "stx"], ["stx110-hcbt", "stx"],
])

export function observedInstruments(frame?: Frame): Set<Group> {
  const groups = new Set<Group>()
  for (const field of frame?.resources ?? []) {
    const group = instrumentIds.get(field.key.split(".")[0])
    if (group && field.status === "observed") groups.add(group)
  }
  for (const op of frame?.operations ?? []) {
    const id = op.deviceId.toLowerCase().replace(/ - sim \d+$/, "")
    const group = instrumentIds.get(id)
    if (group) groups.add(group)
  }
  return groups
}

const description = Reflect.get(selectors, "describeWorkcellEvent") as ((event: ExecutionEvent) => string) | undefined
export const eventLabel = (event: ExecutionEvent) => description?.(event) ?? event.kind
