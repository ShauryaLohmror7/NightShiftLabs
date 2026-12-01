type Fields = Record<string, unknown>
export const fields = (value: unknown): Fields =>
  value !== null && typeof value === "object" && !Array.isArray(value) ? value as Fields : {}
export const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value)
export const textValue = (value: unknown) => value == null ? "Missing" : typeof value === "object" ? JSON.stringify(value) : String(value)

export const plateRows = [..."ABCDEFGH"]
export const plateColumns = Array.from({ length: 12 }, (_, i) => i + 1)
export const wells = plateRows.flatMap(row => plateColumns.map(col => row + col))
export type Read = { label: string; readings: Fields; at?: string }
export type Point = { x: number; y: number }

export function readsFor(plate: Fields): Read[] {
  const reads: Read[] = []
  function add(label: string, values: unknown, at?: unknown) {
    if (values !== null && typeof values === "object" && !Array.isArray(values)) {
      reads.push({ label, readings: fields(values), at: typeof at === "string" ? at : undefined })
    }
  }
  add("Plate read", plate.readings)
  for (const [label, values] of Object.entries(fields(plate.raw))) add("Read " + label, values)
  if (Array.isArray(plate.reads)) {
    plate.reads.forEach((value, i) => {
      const read = fields(value)
      add("Read " + (read.read ?? i + 1), fields(read.readings), read.at)
    })
  }
  for (const key of Object.keys(plate).filter(key => /^read_\d+$/.test(key)).sort((a, b) => Number(a.slice(5)) - Number(b.slice(5)))) {
    const read = fields(plate[key])
    add("Read " + key.slice(5), fields(read.readings), read.at)
  }
  return reads
}

// Plot only timestamped observations. The first read supplies the actual time origin.
export function elapsedMinutes(reads: Read[], index: number): number | undefined {
  const observation = reads[index]?.at
  const origin = reads[0]?.at
  if (!observation || !origin) return
  const zoned = /(?:Z|[+-]\d{2}:\d{2})$/i
  if (!zoned.test(origin) || !zoned.test(observation)) return
  const elapsed = (Date.parse(observation) - Date.parse(origin)) / 60000
  if (Number.isFinite(elapsed)) return elapsed
}

// The v1 result carries coefficients and sample concentrations, without calibration-point pairs.
// Show the supplied function over the reported sample range. Never invent calibration points.
export function fittedLine(plate: Fields): Point[] {
  const { slope, intercept } = fields(plate.fit)
  if (!finite(slope) || !finite(intercept)) return []
  const concentrations = Object.values(fields(plate.samples)).map(sample => fields(sample).conc_ng_ml).filter(finite)
  if (!concentrations.length) return []
  return [...new Set([Math.min(...concentrations), Math.max(...concentrations)])]
    .map(x => ({ x, y: slope * x + intercept })).filter(point => finite(point.y))
}
