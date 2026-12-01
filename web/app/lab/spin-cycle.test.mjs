import assert from "node:assert/strict"
import {readFileSync} from "node:fs"
import {createRequire} from "node:module"
import test from "node:test"
import {JSDOM} from "jsdom"
import React from "react"

test("a growing real capture presents one selected cycle and a single clock-bound replay action",async()=>{
  const dom=new JSDOM("<div id='root'></div>")
  global.window=global.self=dom.window
  global.document=dom.window.document
  global.IS_REACT_ACT_ENVIRONMENT=true
  const load=createRequire(import.meta.url)
  load.extensions[".css"]=module=>{module.exports={}}
  const {SpinCycle}=load("./spin-cycle.tsx")
  const {createRoot}=await import("react-dom/client")
  const {events}=JSON.parse(readFileSync(new URL("../../../evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json",import.meta.url),"utf8"))
  const host=document.getElementById("root"), root=createRoot(host), plays=[]
  let now=Date.parse("2026-12-01T13:09:52Z")
  const {spinIntervals}=load("./spin-playback.ts")
  function CycleList({batch}){
    const [selected,select]=React.useState()
    return React.createElement(SpinCycle,{cycles:spinIntervals(batch),selected,select,now,replay:(...args)=>plays.push(args)})
  }
  const draw=batch=>React.act(()=>root.render(React.createElement(CycleList,{batch})))
  try{
    await draw(events.slice(0,151))
    assert.equal(host.querySelectorAll("article").length,1)
    await draw(events)
    assert.ok(host.querySelectorAll("article").length>=2)
    assert.equal(host.querySelectorAll('[aria-expanded="true"]').length,1)
    assert.ok(host.textContent.includes("Spin command active"))
    const vspin=[...host.querySelectorAll("h3 button")].find(b=>b.textContent.includes("Agilent VSpin"))
    await React.act(()=>vspin.click())
    assert.equal(vspin.getAttribute("aria-expanded"),"true")
    assert.ok(host.textContent.includes("Before spin"))
    await React.act(()=>[...host.querySelectorAll("button")].find(b=>b.textContent==="Replay cycle").click())
    assert.deepEqual(plays,[[Date.parse("2026-12-01T13:20:29.582995Z"),Date.parse("2026-12-01T13:21:06.240Z")]])
    now=plays[0][1]
    await draw([...events])
    assert.equal(vspin.getAttribute("aria-expanded"),"true")
    assert.ok(host.querySelector('[aria-current="step"]').textContent.includes("Standstill confirmed"))
  }finally{await React.act(()=>root.unmount());dom.window.close()}
})
