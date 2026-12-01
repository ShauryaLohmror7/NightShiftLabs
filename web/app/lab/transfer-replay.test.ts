import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import type { ExecutionEvent } from "../../src/client/contracts.generated"
import { indexRecording } from "./recording"
import { recordedTransfers, sampleRoute } from "./transfer-replay"
import { carriageAnchor, stationAnchor } from "./geometry"

const path = "../../../evidence/platform/level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json"
const {events}: {events: ExecutionEvent[]} = JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"))
const intervals = (rows: ExecutionEvent[]) => recordedTransfers(indexRecording({ source:"platform", run:events[0].run_id, events:rows }))

test("genuine Level 6 matches scoped SDK start/end to one emitted plate transfer, at the earlier receipt timestamp", () => {
  const clips = intervals(events)
  assert.equal(clips.length,1)
  const t = clips[0]
  assert.deepEqual([t.from,t.to,t.plate,t.startSequence,t.placementSequence,t.endSequence], ["IN_1","BIOSHAKE","P1",25,29,28])
  assert.equal(t.ended-t.started,6460)
  assert.equal(new Date(t.placed).toISOString(),"2026-12-01T12:52:02.661Z")
  assert.equal(sampleRoute(t,t.started - 1),null)
  assert.deepEqual(sampleRoute(t,t.started)?.carriage,carriageAnchor("IN_1"))
  assert.equal(sampleRoute(t,t.started)?.carried,false)
  const mid = sampleRoute(t,t.started+(t.placed-t.started)*7.5/12)!
  assert.ok(mid.carried && mid.jaw === 124)
  assert.ok(mid.carriage[0] > carriageAnchor("BIOSHAKE")![0] && mid.carriage[0] < carriageAnchor("IN_1")![0])
  assert.deepEqual(mid.plate,mid.tool)
  const release = sampleRoute(t,t.placed)!
  assert.ok(!release.carried && release.jaw===133)
  assert.deepEqual(release.plate,stationAnchor("BIOSHAKE"))
  assert.deepEqual(sampleRoute(t,t.ended)?.carriage,carriageAnchor("BIOSHAKE"))
  assert.equal(sampleRoute(t,t.ended + 1),null)
})

test("withhold reconstruction for missing setup, partial/uncertain operations, mismatched routes and inconsistent clocks", () => {
  assert.deepEqual(intervals(events.slice(0,27)),[])
  assert.deepEqual(intervals(events.filter(e=>e.sequence!==7)),[])
  assert.deepEqual(intervals(events.filter(e=>e.sequence!==28)),[])
  const edit = (sequence: number, patch: (e:ExecutionEvent)=>ExecutionEvent) => events.map(e=>e.sequence===sequence ? patch(e) : e)
  assert.deepEqual(intervals(edit(30,e=>({...e,payload:{...e.payload,to:"OUT_1"}}))),[])
  assert.deepEqual(intervals(edit(28,e=>({...e,payload:{...e.payload,duration_s:3}}))),[])
  assert.deepEqual(intervals(edit(26,e=>({...e,kind:"workcell.transfer.uncertain",plate_id:"P1"}))),[])
  assert.deepEqual(intervals(edit(29,e=>({...e,device_id:"PF400 750 mm, extended reach, on rail - Sim 2"}))),[])
})
