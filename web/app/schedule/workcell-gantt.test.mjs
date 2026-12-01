import assert from "node:assert/strict"
import {createRequire} from "node:module"
import test from "node:test"
import {JSDOM} from "jsdom"
import React from "react"

test("workcell Gantt scopes both chart bases, aligns the cursor and exposes absent data",async()=>{
  const dom=new JSDOM("<div id='root'></div>")
  global.window=global.self=dom.window;global.document=dom.window.document;global.IS_REACT_ACT_ENVIRONMENT=true
  const load=createRequire(import.meta.url);load.extensions[".css"]=m=>{m.exports={}}
  const {WorkcellGantt}=load("./workcell-gantt.tsx"),{createRoot}=await import("react-dom/client")
  const host=document.getElementById("root"),root=createRoot(host)
  const base=Date.parse("2026-12-01T10:00:00Z")
  const ev=(sequence,kind,ms,payload,device_id=null)=>({sequence,kind,payload,device_id,source:"local_mock",
    event_id:"observed-"+sequence,run_id:"run",plan_version:"v1",timestamp:new Date(base+ms).toISOString()})
  const events=[ev(1,"run.started",0,{experiment_id:"experiment"}),ev(2,"operator.requested",200,{form_id:"form"}),
    ev(3,"operator.answered",800,{form_id:"form"}),ev(4,"local.action_observed",900,{operation:"reader.measured"},"reader"),ev(5,"run.completed",1000,{})]
  const interval={action_id:"read",start_s:0,end_s:2,resources:["reader"]}
  const planned={plan:{experiment_id:"experiment",plan_version:"v1",actions:[{action_id:"read"}]},
    schedule:{plan_version:"v1",basis:"estimated",baseline:[interval],intervals:[interval]}}
  const props={run:"run",source:"local_mock",version:"v1",events,planned,clock:base+500}
  const draw=patch=>React.act(()=>root.render(React.createElement(WorkcellGantt,{...props,...patch})))
  const button=label=>[...host.querySelectorAll("button")].find(b=>b.textContent===label || b.getAttribute("aria-label")===label)
  try{
    await draw({})
    assert.equal(host.querySelector("time").dateTime,new Date(base+500).toISOString())
    assert.match(host.textContent,/0 \/ 1 intervals ended/)
    assert.equal(host.querySelectorAll("[data-active=true]").length,1)
    await draw({clock:base+950})
    assert.match(host.textContent,/1 \/ 1 intervals ended/)
    await React.act(()=>button("Planned").click())
    assert.match(host.textContent,/Estimated optimization candidate/)
    assert.match(host.textContent,/0.95 s/)
    await draw({planned:{...planned,plan:{...planned.plan,experiment_id:"other"}}})
    assert.match(host.textContent,/No estimated schedule is linked/)
    await draw({version:"wrong"});assert.match(host.textContent,/identity differs/)
    await React.act(()=>button("Observed").click());await draw({events:[],clock:undefined,planned:undefined})
    assert.match(host.textContent,/No timestamped actions/)
    await React.act(()=>button("Collapse Gantt").click());assert.ok(host.querySelector("[hidden]"))
  }finally{await React.act(()=>root.unmount());dom.window.close()}
})
