import assert from "node:assert/strict"
import {readFileSync} from "node:fs"
import test from "node:test"
import {wire} from "../../src/client/wire"
import type {ExecutionEvent} from "../../src/client/contracts.generated"
import {spinIntervals} from "./spin-playback"

const file=new URL("../../../evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json",import.meta.url)
const records:ExecutionEvent[]=JSON.parse(readFileSync(file,"utf8")).events.map(wire("ExecutionEvent"))

test("the two Level 7 plate receipts attest one SDK cycle with a returned standstill",()=>{
  const cycles=spinIntervals(records), cycle=cycles.find(c=>c.startSequence===65)!
  assert.ok(cycle)
  assert.equal(cycles.filter(c=>c.startSequence===65).length,1)
  assert.equal(cycle.start,Date.parse("2026-12-01T13:09:51.391064Z"))
  assert.equal(cycle.end-cycle.start,205858)
  assert.equal(cycle.confirmedAt-cycle.end,6)
  assert.deepEqual([cycle.endSequence,cycle.standstillSequence,...cycle.sequences],[66,67,68,69])
  assert.deepEqual([cycle.plates,cycle.rcf,cycle.targetSpeed],[["P1","P2"],300,1600])
})

test("a gap, unmatched partner, ambiguous start or target-only receipt cannot attest a spin",()=>{
  const sample=records.filter(e=>e.sequence<=69)
  const replace=(n:number,change:Partial<ExecutionEvent>)=>sample.map(e=>e.sequence===n ? {...e,...change} : e)
  for(const n of [65,66,67,68,69])assert.deepEqual(spinIntervals(sample.filter(e=>e.sequence!==n)),[])
  assert.deepEqual(spinIntervals(replace(64,{timestamp:"2026-12-01T13:14:00Z"})),[])
  assert.deepEqual(spinIntervals(replace(66,{kind:"instrument.operation.interrupted"})),[])
  assert.deepEqual(spinIntervals(replace(67,{payload:{resources:{"hettich.standstill":false}}})),[])
  assert.deepEqual(spinIntervals(replace(69,{plate_id:"P1"})),[])
  assert.deepEqual(spinIntervals(replace(69,{source:"local_mock"})),[])
  assert.deepEqual(spinIntervals(replace(68,{run_id:"other"})),[])
  assert.deepEqual(spinIntervals(replace(66,{plan_version:"other"})),[])
  assert.deepEqual(spinIntervals(replace(69,{device_id:"SBS 300 Robotic - Sim 2"})),[])
  const second=sample.at(-1)!
  for(const change of [{partner:"CW"},{position:"HETTICH_POSITION_1"},{ended_at:"2026-12-01T13:13:17.249999Z"},
    {settings:{...(second.payload.settings as object),target_speed:1200}}]){
    assert.deepEqual(spinIntervals(replace(69,{payload:{...second.payload,...change}})),[])
  }
  assert.deepEqual(spinIntervals([...sample,{...second,sequence:70}]),[])
  const first=sample.find(e=>e.sequence===65)!
  assert.deepEqual(spinIntervals(replace(64,{kind:first.kind,device_id:first.device_id,payload:first.payload})),[])
})

test("Agilent VSpin replay requires returned homing, reciprocal bucket receipts and matching settings",()=>{
  const cycle=spinIntervals(records).find(c=>c.startSequence===182)!
  assert.ok(cycle)
  assert.deepEqual([cycle.model,cycle.rcf,cycle.targetSpeed,cycle.holdSeconds,cycle.standstillSequence,...cycle.sequences],
    ["vspin",null,1000,20,184,185,186])
  assert.equal(cycle.start,Date.parse("2026-12-01T13:20:29.582995Z"))
  assert.equal(cycle.end,Date.parse("2026-12-01T13:21:06.234197Z"))
  assert.equal(cycle.measuredSeconds.toFixed(3),"36.651")
  const keep=(n:number,payload:Record<string,unknown>)=>spinIntervals(records.map(e=>e.sequence===n ? {...e,payload} : e))
  const resource=records.find(e=>e.sequence===184)!, partner=records.find(e=>e.sequence===186)!
  for(const rows of [
    keep(184,{...resource.payload,resources:{"vspin.standstill":true,"vspin.homed":false}}),
    keep(186,{...partner.payload,speed_rpm:1800}),
    keep(186,{...partner.payload,bucket:"VSPIN_BUCKET_1"}),
  ])assert.equal(rows.some(c=>c.startSequence===182),false)
})
