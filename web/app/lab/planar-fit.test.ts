import assert from "node:assert/strict"
import {readFileSync} from "node:fs"
import test from "node:test"
import {fitInventory,planarPose} from "./planar-fit"
import {jointIdentity,jointSeries} from "./joint-sessions"
import type {ExecutionEvent} from "../../src/client/contracts.generated"

const digest="10856a4d37577b790829fc918a2221c2ab9d11c890ddacb2e4982d8deb562a13"
const doc=JSON.parse(readFileSync(new URL("../../../evidence/platform/teach-points/"+digest+".json",import.meta.url),"utf8"))
const day="2026-12-01T"
const scope={name:doc.device.display_name,device:doc.device.id,service:doc.device.service_id,team:doc.team_name,set:doc.device_set,
  before:Date.parse(day+"13:40:00Z"),beforeUtc:day+"13:40:00Z"}

test("36 native targets across nine nests identify the three effective lengths with independent held-out Y checks",()=>{
  assert.equal(doc.points.length,36)
  const fit=fitInventory(doc,scope)!
  assert.equal(fit.count,9)
  assert.deepEqual(fit.lengths.map(Math.round),[302,289,162])
  assert.ok(fit.worst>0.008 && fit.worst<0.009)
  assert.deepEqual(planarPose([300,200,100],{shoulder:0,elbow:0,wrist:0}),[{x:0,y:0},{x:300,y:0},{x:500,y:0},{x:600,y:0}])
  assert.deepEqual(planarPose(fit.lengths,{shoulder:0,elbow:Infinity,wrist:90}),[])
})

test("rejects degenerate, missing, duplicate, inconsistent and unscoped inventory",()=>{
  const damage=(change:(copy:typeof doc)=>void)=>{const copy=structuredClone(doc);change(copy);return fitInventory(copy,scope)}
  assert.equal(damage(c=>{c.points.pop()} )?.count,9) // non-nest row
  const p=doc.points.findIndex((v:{kind:string})=>v.kind==="NEST")
  assert.equal(damage(c=>c.points.splice(p,1)),undefined)
  assert.equal(damage(c=>c.points.push(c.points[p])),undefined)
  assert.equal(damage(c=>{c.points[p].joints.rail+=15}),undefined)
  assert.equal(damage(c=>{for(const t of c.points) t.joints.elbow=t.joints.wrist=t.joints.shoulder=0}),undefined)
  for(const key of ["device","service","name","team","set"]) assert.equal(fitInventory(doc,{...scope,[key]:"other"}),undefined)
  assert.equal(fitInventory({...doc,source:"local_mock"},scope),undefined)
})

test("a registry collected after run start and before observer start applies to that session only",()=>{
  const raw={source:"platform",platform_run_id:"fixture",controller_run_id:"fixture",experiment_id:"fixture",workflow_slug:"l7",plan_version:"v1",
    team_name:doc.team_name,device_set:doc.device_set,start_time:day+"13:08:00Z"}
  const event:ExecutionEvent={schema_version:"1",sequence:1,source:"platform",run_id:"fixture",plan_version:"v1",event_id:"start",kind:"remote_identity",timestamp:raw.start_time,
    payload:{receipt:"started"}}
  const id=jointIdentity(raw,[event])!
  function fit(started_at:string) {
    const session={...raw,kind:"pf400.joint_positions",status:"observing",stale_after_ms:3000,start_event_id:"start",session_id:"fixture-series",
      device:doc.device,started_at,updated_at:day+"13:41:00Z",samples:[{sequence:1,received_at:day+"13:40:30Z",sensor_at:null,joints:doc.points[0].joints}]}
    const sample=jointSeries({sessions:[session]},id).samples[0]
    assert.equal(sample.scope?.beforeUtc,started_at)
    return fitInventory(doc,sample.scope)
  }
  assert.equal(fit(day+"13:24:36.903628Z"),undefined)
  assert.equal(fit(day+"13:24:36.903630Z")?.count,9)
  assert.equal(fit(day+"13:40:00Z")?.digest,digest)
})
