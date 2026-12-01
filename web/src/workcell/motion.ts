// Display coordinates belong to B09's schematic. These samples are never device telemetry.
export type Point = readonly [number, number, number]
export type LocationSample = { location: string; atMs: number }
export const MOTION_MS = 300

export type PositionMarker = {
  status: "observed" | "pending" | "unknown" | "stale"
  location: string | null
  samples: readonly LocationSample[]
}

// Preserve the anchor just before the smoothing window and changes within it.
// Repeated observations of a stationary object must not restart its animation.
export function appendSample(previous: readonly LocationSample[], next: LocationSample) {
  let first = 0
  while (first + 1 < previous.length && previous[first + 1].atMs <= next.atMs - MOTION_MS) first++
  const recent = previous.slice(first)
  if (recent.at(-1)?.location !== next.location) recent.push(next)
  return recent
}

export function samplePosition(
  marker: PositionMarker,
  resolve: (location: string) => Point | null,
  nowMs: number,
  { reducedMotion = false } = {},
): Point | null {
  if (marker.status !== "observed" || marker.location === null || !Number.isFinite(nowMs)) return null
  const destination = resolve(marker.location)
  const samples = marker.samples
  if (!destination || !samples.length || nowMs < samples[samples.length - 1].atMs) return null
  if (reducedMotion || samples.length === 1 || nowMs >= samples[samples.length - 1].atMs + MOTION_MS) {
    return destination
  }

  // Ease each observed displacement after its arrival. Overlapping displacements
  // add continuously when the next observation arrives during an animation.
  let previous = resolve(samples[0].location)
  if (!previous) return destination
  const point: [number, number, number] = [...previous]
  for (const sample of samples.slice(1)) {
    const next = resolve(sample.location)
    if (!next) return destination
    const t = Math.min(1, (nowMs - sample.atMs) / MOTION_MS)
    const fraction = t * t * (3 - 2 * t)
    for (let axis = 0; axis < 3; axis++) point[axis] += (next[axis] - previous[axis]) * fraction
    previous = next
  }
  return point
}
