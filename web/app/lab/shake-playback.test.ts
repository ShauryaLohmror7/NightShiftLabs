import assert from "node:assert/strict"
import test from "node:test"
import {readFileSync} from "node:fs"
import {wire} from "../../src/client/wire"
import {shakeCueAt,shakeIntervals} from "./shake-playback"

const file=new URL("../../../evidence/platform/level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json",import.meta.url)
const records=JSON.parse(readFileSync(file,"utf8")).events.map(wire("ExecutionEvent")) as ReturnType<ReturnType<typeof wire<"ExecutionEvent">>>[]

test("recorded BioShake motion uses returned start/end time and commanded speed",()=>{
  const windows=shakeIntervals(records)
  assert.equal(windows.length,1)
  const w=windows[0]
  assert.deepEqual([w.startSequence,w.sequence,w.rpm],[35,41,600])
  assert.equal(w.end-w.start,62324)
  assert.equal(shakeCueAt(windows,w.start-1),undefined)
  assert.equal(shakeCueAt(windows,w.start+25)?.phase,Math.PI/2)
  assert.equal(shakeCueAt(windows,w.end),undefined)
})

test("missing, conflicting or foreign receipts cannot animate the shaker",()=>{
  assert.deepEqual(shakeIntervals(records.filter(e=>e.sequence!==36)),[])
  assert.deepEqual(shakeIntervals(records.filter(e=>e.sequence!==41)),[])
  const receipt=records.find(e=>e.sequence===41)!
  assert.deepEqual(shakeIntervals([...records,{...receipt,sequence:records.at(-1)!.sequence+1}]),[])
  assert.deepEqual(shakeIntervals(records.map(e=>e===receipt?{...e,run_id:"different-run"}:e)),[])
})
