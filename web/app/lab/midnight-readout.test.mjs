import assert from "node:assert/strict"
import {createRequire} from "node:module"
import test from "node:test"
import React from "react"
import {JSDOM} from "jsdom"

const dom=new JSDOM("<main></main>",{url:"http://localhost/lab"})
global.window=global.self=dom.window
global.document=dom.window.document
global.IS_REACT_ACT_ENVIRONMENT=true
window.matchMedia=()=>({matches:true,addEventListener(){},removeEventListener(){}})
const load=createRequire(import.meta.url)
load.extensions[".css"]=module=>{module.exports={}}
const {midnightAt}=load("./midnight-readout.tsx")
const {Playback}=load("./monitor.tsx")
const {createRoot}=await import("react-dom/client")
const run="fixture-queue", version="fixture-v", plate_id="P1"
const reader="Infinite 200 Pro - Sim 1",robot="PF400 750 mm, extended reach, on rail - Sim 1"
const at=(n)=>new Date(Date.UTC(2026,0,1)+n*30000).toISOString()
const ev=(sequence,kind,payload,identity={})=>({sequence,kind,payload,timestamp:at(sequence),
  plan_version:version,run_id:run,event_id:"receipt-"+sequence,source:"platform",schema_version:"1",...identity})
function trace(values={A2:0.005,H11:0.004},destination="OUT_1") {
  return [
    ev(1,"remote_identity",{receipt:"started"}),
    ev(2,"workcell.inventory.confirmed",{plate_locations:{P1:"IN_1"}},{action_id:"setup"}),
    ev(3,"instrument.measurement",{readings:values,wavelength_nm:492},{device_id:reader}),
    ev(4,"midnight.qc.classified",{status:"classified",readings:values,mean_od:(values.A2+values.H11)/2,
      classification:destination==="OUT_1"?"ACCEPTED":"REVIEW_REQUIRED",final_station:destination},{plate_id,action_id:"classify"}),
    ev(5,"action.requested",{from:"READER",to:destination},{plate_id,device_id:robot,action_id:"transfer-3"}),
    ev(6,"plate.location.observed",{from:"READER",to:destination,mover:"robot"},{plate_id,device_id:robot,action_id:"transfer-3"}),
    ev(7,"workcell.inventory.completed",{plate_locations:{P1:destination},resources:{"reader.carrier":"retracted","bioshake.clamp":"released",
      "bioshake.idle":true,"robot.pose":"SAFE_"+destination}},{plate_id,action_id:"cleanup"})
  ]
}
const project=(events,sequence=Number.MAX_SAFE_INTEGER)=>midnightAt(events,sequence,run,version)
test("sequence prefixes independently establish reader, decision, placement and final workcell state",()=>{
  const events=trace()
  assert.deepEqual(project(events,1),{})
  assert.equal(project(events,2).location.station,"IN_1")
  assert.equal(project(events,2).sample,undefined)
  assert.deepEqual(project(events,3).sample.wells,{A2:0.005,H11:0.004})
  assert.equal(project(events,3).decision,undefined)
  const decision=project(events,5)
  assert.equal(decision.decision.classification,"ACCEPTED")
  assert.equal(decision.decision.destination,"OUT_1")
  assert.equal(decision.location.station,"IN_1")
  assert.equal(decision.cleanup,undefined)
  assert.equal(project(events,6).location.station,"OUT_1")
  assert.equal(project(events,6).cleanup,undefined)
  assert.equal(project(events,7).cleanup.sequence,7)
  assert.equal(project(events,3).decision,undefined)
})
test("one high well chooses review even when the mean is under the limit; contradictory decisions fail closed",()=>{
  const events=trace({A2:0.006,H11:0.001},"OUT_2")
  assert.equal(project(events).decision.classification,"REVIEW_REQUIRED")
  assert.equal(project(events).cleanup.sequence,7)
  const contradictory=trace({A2:0.006,H11:0.001},"OUT_1")
  assert.equal(project(contradictory).conflict,true)
})
test("missing and foreign observations cannot establish placement or cleanup",()=>{
  const events=trace()
  for (const corrupt of [{run_id:"other"},{source:"local_mock"},{plan_version:"other"}]) {
    assert.deepEqual(project([{...events[2],...corrupt}]),{conflict:true})
  }
  assert.equal(project([{...events[2],device_id:"unassigned-measurement"}]).sample,undefined)
  const summary=ev(8,"reported_result",{result:{final_station:"OUT_1"}})
  assert.deepEqual(project([summary]),{})
  assert.equal(project([...events.slice(0,5),events[6]]).cleanup,undefined)
  const cleanup={...events[6],payload:{...events[6].payload,resources:{...events[6].payload.resources,"bioshake.idle":false}}}
  assert.equal(project([...events.slice(0,6),cleanup]).cleanup,undefined)
  const lost=project([...events,ev(8,"workcell.transfer.uncertain",{requires_reconciliation:true},{plate_id})])
  assert.equal(lost.cleanup,undefined)
  assert.equal(lost.location,undefined)
})
test("missing H11 leads to an explicit withheld decision with neither mean nor destination",()=>{
  const partial=ev(1,"instrument.measurement",{readings:{A2:0.003},wavelength_nm:492},{device_id:reader})
  const withheld=ev(2,"midnight.qc.withheld",{status:"attention_required",reason:"The reader must return exactly A2 and H11.",
    classification:null,readings:null,mean_od:null,final_station:null},{plate_id,action_id:"classify"})
  const view=project([partial,withheld])
  assert.equal(view.withheld.sequence,2)
  assert.equal(view.sample,undefined)
  assert.equal(view.decision,undefined)
  assert.equal(view.conflict,undefined)
})
test("the 16× shortcut rewinds the shared playhead and preserves recorded waits; seeking rewinds the readout",async()=>{
  const root=createRoot(document.querySelector("main"))
  const events=trace()
  const recording={demo:"midnight-express",source:"platform",run,platformId:"test-remote",status:"completed",events}
  try {
    await React.act(async()=>root.render(React.createElement(Playback,{recording})))
    const panel=document.querySelector('[aria-label="Midnight Express QC at playhead"]')
    const slider=document.querySelector('[aria-label="Recording event"]')
    const speed=document.querySelector("select:has(option[value='16'])")
    const scrub=async index=>React.act(async()=>{
      Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,"value").set.call(slider,String(index))
      slider.dispatchEvent(new window.Event("input",{bubbles:true}))
    })
    assert.doesNotMatch(panel.textContent,/0\.005|ACCEPTED|OUT_1|Cleanup confirmed/)
    await scrub(2)
    assert.match(panel.textContent,/H11 · 0\.004 OD/)
    assert.doesNotMatch(panel.textContent,/ACCEPTED|OUT_1|Cleanup confirmed/)
    await scrub(3)
    assert.match(panel.textContent,/selected destination OUT_1/)
    assert.doesNotMatch(panel.textContent,/P1 at OUT_1|Cleanup confirmed/)
    await scrub(5)
    assert.match(panel.textContent,/P1 at OUT_1/)
    assert.doesNotMatch(panel.textContent,/Cleanup confirmed/)
    await scrub(6)
    assert.match(panel.textContent,/Cleanup confirmed/)
    await React.act(async()=>panel.querySelector("button").click())
    await React.act(async()=>{await new Promise(r=>setTimeout(r,60))})
    assert.equal(speed.value,"16")
    assert.equal(slider.value,"0")
    assert.doesNotMatch(panel.textContent,/0\.005|ACCEPTED|OUT_1|Cleanup confirmed/)
    const time=document.querySelector('[aria-label="Recorded playhead time"]').dateTime
    assert.ok(Date.parse(time)>=Date.parse(at(1))&&Date.parse(time)<Date.parse(at(2)))
    await React.act(async()=>root.render(React.createElement(Playback,{recording:{...recording,demo:undefined}})))
    assert.equal(document.querySelector('[aria-label="Midnight Express QC at playhead"]'),null)
  } finally {await React.act(async()=>root.unmount())}
})
