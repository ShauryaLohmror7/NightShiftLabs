import { mkdir, readFile, rmdir, stat, unlink, writeFile } from "node:fs/promises"
import { basename, join, resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { readRecording } from "../src/client/replay"
import { wire } from "../src/client/wire"
import type { ExecutionEvent } from "../src/client/contracts.generated"

type Source = "platform" | "local_mock"

function publicId(value: unknown): string {
  // IDs in the controller handoff must be public references, never labels or credentials.
  if (typeof value !== "string" || !/^[a-zA-Z0-9._:-]{1,128}$/.test(value) ||
      /^(sk-|gh[pousr]_|github_pat_|eyJ|AKIA|ASIA)/i.test(value)) {
    throw new Error("Recording contains a non-public identifier.")
  }
  return value
}

const statuses = new Set(["queued", "running", "awaiting_operator", "stopped", "blocked", "completed", "failed"])

function project(event: ExecutionEvent): ExecutionEvent {
  const payload: ExecutionEvent["payload"] = {}
  if (typeof event.payload.status === "string" && statuses.has(event.payload.status)) payload.status = event.payload.status
  for (const key of ["sdk_run_id", "platform_run_id"]) {
    if (event.payload[key] !== undefined) payload[key] = publicId(event.payload[key])
  }
  let measurement: unknown
  if (event.kind === "reader_measurement") measurement = event.payload
  if (event.kind === "reported_result") measurement = event.payload.result
  if (event.kind === "result.logged" && typeof event.payload.message === "string" &&
      event.payload.message.startsWith("RESULT ")) {
    try { measurement = JSON.parse(event.payload.message.slice(7)) }
    catch { throw new Error("The recorded RESULT line contains invalid JSON.") }
  }
  if (measurement && typeof measurement === "object" && "readings" in measurement) {
    const values = measurement.readings
    if (values && typeof values === "object" && !Array.isArray(values)) {
      const readings = Object.fromEntries(Object.entries(values).filter(([well, od]) =>
        /^[A-H]([1-9]|1[0-2])$/.test(well) && typeof od === "number" && Number.isFinite(od)))
      if (Object.keys(readings).length) payload.readings = readings
    }
    if ("wavelength_nm" in measurement && typeof measurement.wavelength_nm === "number" &&
        Number.isFinite(measurement.wavelength_nm)) payload.wavelength_nm = measurement.wavelength_nm
  }
  return {
    schema_version: "1", event_id: publicId(event.event_id), run_id: publicId(event.run_id),
    sequence: event.sequence, timestamp: event.timestamp, kind: publicId(event.kind),
    plan_version: publicId(event.plan_version), source: event.source, payload,
  }
}

export async function exportRecording(source: Source, input: string, directory: string, sdkRunId?: string) {
  if (source !== "platform" && source !== "local_mock") throw new Error("Choose a supported recording source.")
  if (source === "platform") publicId(sdkRunId)
  if ((await stat(input)).size > 8 * 1024 * 1024) throw new Error("Recording exceeds the replay viewer's size limit.")
  const raw = await readFile(input, "utf8")
  // The committed fixture is one pretty-printed JSON object. The viewer accepts arrays or JSONL.
  let content = raw
  if (input.endsWith(".json") && raw.trimStart().startsWith("{")) {
    try { content = JSON.stringify([JSON.parse(raw)]) }
    catch { throw new Error("The event JSON is invalid.") }
  }
  const events = await readRecording(new File([content], basename(input)), wire("ExecutionEvent"))
  if (events.some(e => e.source !== source)) throw new Error("Recording source does not match the export.")
  if (source === "platform") {
    const ids = events.flatMap(e => [e.payload.sdk_run_id, e.payload.platform_run_id]).filter(id => id !== undefined)
    if (!ids.length || ids.some(id => id !== sdkRunId)) throw new Error("The controller SDK run ID does not match the recording.")
  }
  const safe = events.map(project)
  const jsonl = safe.map(e => JSON.stringify(e)).join("\n") + "\n"
  const title = source === "platform" ? "Platform simulation recording" : "Local mock fixture"
  const escape = (text: string) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
  const rows = safe.map(e => `<tr><td>${e.sequence}</td><td>${escape(e.timestamp)}</td><td>${escape(e.kind)}</td><td><pre>${escape(JSON.stringify(e.payload, null, 2))}</pre></td></tr>`).join("\n")
  const html = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>${title}</title><style>body{font:18px system-ui;color:#102e30;max-width:76rem;margin:5vw}td,th{padding:.5rem;text-align:left;border-bottom:1px solid #bbb;vertical-align:top}pre{margin:0;white-space:pre-wrap}table{border-collapse:collapse}</style>
<h1>${title}</h1><p>Recorded run ${escape(safe[0].run_id)} · Plan ${escape(safe[0].plan_version)}</p>
<p>Excerpt covers sequences ${safe[0].sequence} through ${safe.at(-1)!.sequence}. Export includes event metadata, recorded status and available numeric well readings.</p>
<table><thead><tr><th>Sequence</th><th>Time</th><th>Event</th><th>Public payload</th></tr></thead><tbody>${rows}</tbody></table></html>\n`
  await mkdir(directory, { mode: 0o700 })
  const created: string[] = []
  try {
    for (const [name, data] of [["events.jsonl", jsonl], ["index.html", html]]) {
      const path = join(directory, name)
      created.push(path)
      await writeFile(path, data, { mode: 0o600, flag: "wx" })
    }
  } catch (error) {
    for (const path of created) await unlink(path).catch(() => {})
    await rmdir(directory).catch(() => {})
    throw error
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const [source, input, directory, sdkRunId] = process.argv.slice(2)
  exportRecording(source as Source, input, directory, sdkRunId).then(() => {
    console.log("Created events.jsonl and the offline index.html.")
  }).catch(error => {
    console.error(error instanceof Error && !("code" in error) ? error.message : "Could not read the recording or create a new export directory.")
    process.exitCode = 1
  })
}
