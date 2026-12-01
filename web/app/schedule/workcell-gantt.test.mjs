import assert from "node:assert/strict"
import {createRequire} from "node:module"
import test from "node:test"
import {JSDOM} from "jsdom"
import React from "react"

test("workcell Gantt scopes both chart bases, aligns the cursor and exposes absent data",async()=>{
  const dom=new JSDOM("<div id='root'></div>")
  global.window=global.self=dom.window;global.document=dom.window.document;global.IS_REACT_ACT_ENVIRONMENT=true
  const load=createRequire(import.meta.url);load.extensions[".css"]=m=>{m.exports={}}
  const {WorkcellGantt,useObservedTiming}=load("./workcell-gantt.tsx"),{createRoot}=await import("react-dom/client")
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
  function Chart(props){return React.createElement(WorkcellGantt,{...props,...useObservedTiming(props)})}
  const draw=patch=>React.act(()=>root.render(React.createElement(Chart,{...props,...patch})))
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

test("the workcell clock requires a platform start and keeps observation age separate from elapsed time",async()=>{
  const load=createRequire(import.meta.url)
  load.extensions[".css"]=m=>{m.exports={}}
  const {PlatformClock}=load("../lab/platform-clock.tsx")
  const {renderToStaticMarkup}=await import("react-dom/server")
  const render=(items,at,mode)=>renderToStaticMarkup(React.createElement(PlatformClock,{items,at,mode}))
  const mark=at=>({at,stamp:new Date(at).toISOString(),ref:"platform"})
  const start={lane:"Platform clock",name:"Workflow start",start:mark(1000)}
  const wait={lane:"Controller state",name:"AWAITING_INPUT",start:mark(4000)}
  assert.equal(render([],5000,"latest"),"")
  assert.equal(render([start],undefined,"latest"),"")
  assert.match(render([start,wait],500,"paused"),/Before platform start/)
  assert.doesNotMatch(render([start,wait],2000,"playing"),/awaiting input/)
  const latest=render([start,wait],91000,"latest")
  assert.match(latest,/01:30/)
  assert.match(latest,/awaiting input/)
  assert.match(latest,/Latest observation/)
  const ended=render([{...start,name:"Workflow execution",end:mark(11100)}],60000,"paused")
  assert.match(ended,/00:10/)
  assert.match(ended,/Recorded end/)
})
