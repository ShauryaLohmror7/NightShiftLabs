import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import test from "node:test"

const require=createRequire(import.meta.url)
require.extensions[".css"]=()=>{}
const {captureIntervals}=require("./capture-gantt.tsx")

test("the authenticated Level 1 server clock and sparse observation sequences stay distinct",()=>{
  const capture=JSON.parse(readFileSync(new URL("../../../evidence/platform/level-1/d19de0a1-61d6-464c-b971-2e20c19fba30.json",import.meta.url)))
  const items=captureIntervals(capture)
  const server=items.find(item=>item.lane==="Platform clock")
  assert.equal((server.end.at-server.start.at)/1000,302.148)
  const waits=items.filter(item=>item.lane==="Operator")
  assert.deepEqual(waits.map(item=>[item.start.sequence,item.end.sequence]),[[7,9],[12,14],[19,21]])
  const states=items.filter(item=>item.lane==="Controller state")
  assert.equal(states.filter(item=>item.name==="COMPLETED").length,1)
  assert.ok(states.every(item=>item.end===undefined))
  assert.equal(items.find(item=>item.name==="Reader measurement").start.sequence,17)
  assert.ok(waits[0].start.ref.includes(capture.events.find(e=>e.payload.controller_sequence===7).event_id))
})

test("concurrent matched device operations retain their IDs and independent durations",()=>{
  function e(seq,device,kind,operation,time,extra={}) {
    return {event_id:"e"+seq,run_id:"run",plan_version:"v1",source:"platform",sequence:seq,device_id:device,action_id:"step-"+device,
      timestamp:"2026-12-01T10:00:"+time+"Z",kind:"instrument.operation."+kind,payload:{operation,...extra}}
  }
  const events=[e(10,"reader","started","read","00"),e(11,"shaker","started","mix","01"),
    e(13,"shaker","completed","mix","03",{duration_s:1.9}),e(14,"reader","completed","read","05"),
    e(19,"shaker","completed","other","12"),e(20,"loader","started","load","14")]
  const items=captureIntervals({events,timeline:[]})
  assert.deepEqual(items.map(item=>[item.start.ref,item.end?.ref,item.reported??null]),[
    ["e10","e14",null],["e11","e13",1.9],["e19",undefined,null],["e20",undefined,null]])
  assert.deepEqual(captureIntervals({events:[],timeline:[]}),[])
  assert.equal(captureIntervals({events:[events[0],{...events[0],event_id:"duplicate",sequence:11},events[3]],timeline:[]})
    .filter(item=>item.end).length,0)
})
