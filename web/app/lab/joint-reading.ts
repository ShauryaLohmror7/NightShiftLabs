import type { InventoryScope } from "./planar-fit"
import type { Point } from "./geometry"

export const jointAxes = [
  ["rail", "Rail", "mm"], ["column", "Column", "mm"], ["shoulder", "Shoulder", "°"],
  ["elbow", "Elbow", "°"], ["wrist", "Wrist", "°"], ["gripper", "Gripper", "mm"],
] as const
export type JointAxes = Record<typeof jointAxes[number][0], number>
export type JointSample = { axes: JointAxes; time: number; utc: string; sequence: number; session: string; stoppedAt?: number; previousRail?: {value:number; time:number}; scope?: InventoryScope }
export type JointCursor = { sample?: JointSample; current: boolean }

export function firstJointAfter(samples: readonly JointSample[], time: number) {
  let lo = 0, hi = samples.length
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2)
    if (samples[mid].time <= time) lo = mid + 1
    else hi = mid
  }
  return lo
}

export function jointAt(samples: readonly JointSample[], time: number, freshMs: number): JointCursor {
  if (!Number.isFinite(time) || !Number.isFinite(freshMs) || freshMs <= 0) return { current: false }
  const sample = samples[firstJointAfter(samples, time) - 1]
  return { sample, current: Boolean(sample && time - sample.time < freshMs && (sample.stoppedAt === undefined || time <= sample.stoppedAt)) }
}

// DEVICES defines a centered one-metre Y rail. Camera x points in the opposite direction.
// Directly render only this calibrated axis. The other five readings use native units.
export function measuredCarriage(sample: JointSample): Point | null {
  const rail = sample.axes.rail
  return Number.isFinite(rail) && Math.abs(rail) <= 500 ? [rail === 0 ? 0 : -rail / 100, 0.16, 1.7] : null
}
