import { selectWorkcell } from "../../src/workcell"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { carriageAnchor, stationAnchor, type Point } from "./geometry"
import type { indexRecording } from "./recording"

type Index = ReturnType<typeof indexRecording>

export type RecordedTransfer = {
  plate: string; action: string; from: string; to: string; fromNest: string; toNest: string; device: string
  startIndex: number; finalIndex: number; started: number; placed: number; ended: number
  startSequence: number; placementSequence: number; endSequence: number
}

// Only the rotor position exposed at the Hettich door has an external robot nest.
// Slot and bucket names stay internal to their own instruments.
function accessNest(location: string, before: ReturnType<typeof selectWorkcell>, events: (ExecutionEvent | undefined)[],
  arm: string, startSequence: number, endSequence: number): string | undefined {
  if (stationAnchor(location)) return location
  const rotor = /^HETTICH_POSITION_([12])$/.exec(location)
  if (!rotor) return
  const device = arm.replace("PF400 750 mm, extended reach, on rail", "SBS 300 Robotic")
  const expected: Record<string, string | number> = { "hettich.door": "open", "hettich.position": Number(rotor[1]) }
  for (const [key, value] of Object.entries(expected)) {
    const field = before.resources.find(f => f.key === key)
    if (field?.status !== "observed" || field.value !== value ||
        !events.some(e => e && e.event_id === field.evidence?.eventId && e.device_id === device)) return
  }
  for (const e of events) {
    if (!e || e.sequence <= startSequence || e.sequence >= endSequence || e.device_id !== device) continue
    const fields = e.payload.resources
    if (e.kind === "instrument.operation.started" || (fields && typeof fields === "object" && !Array.isArray(fields) &&
        Object.entries(fields).some(([key, value]) => key in expected && expected[key] !== value))) return
  }
  return "HETTICH"
}

// An action request supplies intent only. Join it to an exclusive, scoped SDK call and its
// returned placement. Refuse ambiguous starts, broken continuity and conflicting receipts.
export function recordedTransfers(index: Index): RecordedTransfer[] {
  const transfers: RecordedTransfer[] = []
  const events = index.entries.map(entry => entry.event)
  for (let i = 0; i < events.length; i++) {
    const request = events[i]
    if (!request || i === 0 || request.source !== "platform" || request.kind !== "action.requested" ||
        request.payload.emitted_kind !== "workcell.transfer.started" || request.payload.mover !== "robot" ||
        !request.plate_id || !request.action_id) continue
    const action = request.action_id, plate = request.plate_id
    const start = events[i + 1]
    if (!start || start.kind !== "instrument.operation.started" || start.payload.operation !== "transfer plate" ||
        !start.device_id?.match(/^PF400 750 mm, extended reach, on rail - Sim [1-9][0-9]*$/) ||
        start.sequence !== request.sequence + 1 || start.source !== request.source || start.run_id !== request.run_id ||
        start.plan_version !== request.plan_version || (request.device_id !== "robot" && request.device_id !== start.device_id)) continue
    let completed: ExecutionEvent | undefined
    let receipt: ExecutionEvent | undefined
    let finalIndex = i + 1
    let conflicted = false
    for (let j = i + 2; j < events.length; j++) {
      const row = events[j]
      if (!row || row.sequence !== request.sequence + j - i || row.run_id !== request.run_id || row.plan_version !== request.plan_version || row.source !== "platform") {
        conflicted = !receipt
        break
      }
      if (row.kind === "action.requested" && row.payload.mover === "robot") break
      if (row.kind === "connection.stale" || row.kind === "connection.disconnected" ||
          (row.plate_id === plate && (row.kind === "workcell.transfer.uncertain" || row.kind === "plate.location.uncertain"))) {
        conflicted = !receipt
        break
      }
      if (row.device_id === start.device_id && row.payload.operation === "transfer plate") {
        if (row.kind === "instrument.operation.interrupted" || row.kind === "instrument.operation.started") break
        if (row.kind === "instrument.operation.completed") {
          if (completed) { conflicted = true; break }
          completed = row
        }
      }
      if (row.kind === "plate.location.observed" && row.plate_id === plate) {
        if (row.action_id !== action || row.payload.mover !== "robot") break
        if (receipt && (row.payload.from !== receipt.payload.from || row.payload.to !== receipt.payload.to)) {
          conflicted = true
          break
        }
        if (!receipt && row.device_id === start.device_id) receipt = row
        if (receipt) finalIndex = j
      }
      if (receipt && row.device_id === "robot" && row.payload.emitted_kind === "workcell.transfer.completed") break
    }
    if (!completed || !receipt || conflicted) continue
    const { from, to } = receipt.payload
    if (typeof from !== "string" || typeof to !== "string" || from === to ||
        (request.payload.from !== undefined && request.payload.from !== from) ||
        (request.payload.to !== undefined && request.payload.to !== to)) continue
    const started = Date.parse(start.timestamp), placed = Date.parse(receipt.timestamp), ended = Date.parse(completed.timestamp)
    const duration = completed.payload.duration_s
    if (!(started < placed && placed <= ended) || typeof duration !== "number" ||
        Math.abs((ended - started) - 1000 * duration) > 25) continue
    const before = selectWorkcell(index.stateAt(i - 1), { nowMs: started, replay: true })
    if (!before.plates.some(p => p.id === plate && p.location === from && p.status === "observed")) continue
    const fromNest = accessNest(from, before, events, start.device_id, start.sequence, completed.sequence)
    const toNest = accessNest(to, before, events, start.device_id, start.sequence, completed.sequence)
    if (!fromNest || !toNest || fromNest === toNest) continue
    transfers.push({ plate, action, from, to, fromNest, toNest, device: start.device_id, startIndex: i + 1, finalIndex, started,
      placed, ended, startSequence: start.sequence, placementSequence: receipt.sequence, endSequence: completed.sequence })
  }
  return transfers
}

export type RouteSample = {
  carriage: Point; tool: Point; plate: Point; carried: boolean; jaw: number; label: string; fraction: number
}
type Node = { site: string; pose: "SAFE" | "TRANSITION" | "APPROACH" | "NEST"; grip: boolean; held: boolean }
function waypoint(node: Node) {
  const carriage = carriageAnchor(node.site)!, nest = stationAnchor(node.site)!
  // DEVICES defines the vertical approach and transition offsets. The folded tip and
  // transition setback are schematic because the capture has no measured joint path.
  const tool: Point = node.pose === "NEST" ? nest : node.pose === "APPROACH" ? [nest[0], nest[1] + .25, nest[2]] :
    node.pose === "TRANSITION" ? [nest[0], nest[1] + 1.2, (nest[2] + carriage[2]) / 2] :
    [carriage[0] + .2, 1.72, carriage[2] - .32]
  return { carriage, tool }
}
export function sampleRoute(transfer: RecordedTransfer, now: number): RouteSample | null {
  if (!Number.isFinite(now) || now < transfer.started || now > transfer.ended) return null
  const source = transfer.fromNest, destination = transfer.toNest
  const nodes: Node[] = []
  const add = (site: string, pose: Node["pose"], grip: boolean, held = grip) => nodes.push({ site, pose, grip, held })
  for (const pose of ["SAFE", "TRANSITION", "APPROACH", "NEST"] as const) add(source, pose, false)
  for (const pose of ["NEST", "APPROACH", "TRANSITION", "SAFE"] as const) add(source, pose, true)
  for (const pose of ["SAFE", "TRANSITION", "APPROACH", "NEST"] as const) add(destination, pose, true)
  add(destination, "NEST", false)
  for (const pose of ["APPROACH", "TRANSITION", "SAFE"] as const) add(destination, pose, false)
  const release = 12
  const step = now < transfer.placed ? release * (now - transfer.started) / (transfer.placed - transfer.started)
    : release + (nodes.length - 1 - release) * ((now - transfer.placed) / (transfer.ended - transfer.placed || 1))
  const i = Math.min(nodes.length - 1, Math.floor(step)), j = Math.min(nodes.length - 1, i + 1)
  const left = nodes[i], right = nodes[j], a = waypoint(left), b = waypoint(right)
  const t = step - i
  const eased = t * t * (3 - 2 * t)
  const lerp = (p: Point, q: Point): Point => [p[0] + (q[0] - p[0]) * eased, p[1] + (q[1] - p[1]) * eased, p[2] + (q[2] - p[2]) * eased]
  const tool = lerp(a.tool, b.tool), carried = left.held
  return { carriage: lerp(a.carriage, b.carriage), tool, carried, jaw: (left.grip ? 124 : 133) + ((right.grip ? 124 : 133) - (left.grip ? 124 : 133)) * eased,
    plate: carried ? tool : stationAnchor(now < transfer.placed ? source : destination)!,
    label: left.pose + " · " + left.site, fraction: (now - transfer.started) / (transfer.ended - transfer.started) }
}
