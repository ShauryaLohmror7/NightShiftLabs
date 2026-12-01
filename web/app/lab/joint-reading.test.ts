import test from "node:test"
import assert from "node:assert/strict"
import { jointIdentity, jointSeries } from "./joint-sessions"
import { jointAt, measuredCarriage } from "./joint-reading"
import type { ExecutionEvent } from "../../src/client/contracts.generated"

const at = (ms: number) => new Date(Date.UTC(2020,0,1)+ms).toISOString()
const source = { source:"platform", controller_run_id:"fixture-controller", platform_run_id:"fixture-platform",
  experiment_id:"fixture/experiment", plan_version:"v:1", workflow_slug:"w07-kinetic-read",
  team_name:"fixture-team", device_set:"sim-1", start_time:at(200), end_time:at(10_000) }
const receipt: ExecutionEvent = { schema_version:"1", event_id:"fixture-start", run_id:source.controller_run_id,
  sequence:1, timestamp:at(100), source:"platform", kind:"remote_identity", plan_version:source.plan_version, payload:{receipt:"started"} }
const identity = jointIdentity(source,[receipt])!
const joints = { rail:-500, column:95, shoulder:0, elbow:180, wrist:-90, gripper:124 }
const device = { id:"fixture-device",service_id:"00000000-0000-4000-8000-000000000033",display_name:"PF400 750 mm, extended reach, on rail - Sim 1" }
const session = { ...source, start_event_id:receipt.event_id, session_id:"fixture-session", device,
  kind:"pf400.joint_positions", status:"observing", stale_after_ms:3000, started_at:at(100), updated_at:at(1000),
  samples:[{sequence:2, sensor_at:null, received_at:"2020-01-01T00:00:00.250500Z", joints},
    {sequence:3,sensor_at:null,received_at:at(750),joints:{...joints,rail:0}}] }
const read = (doc:unknown) => jointSeries({sessions:[doc]},identity)

test("require one matching remote start receipt and the capture's controller, version and bounded run clock",()=>{
  assert.equal(identity.from,Date.parse(at(200)))
  assert.equal(jointIdentity(source,[receipt,receipt]),undefined)
  assert.equal(jointIdentity({...source,end_time:at(0)},[receipt]),undefined)
  assert.equal(jointIdentity({...source,start_time:null},[receipt]),undefined)
  assert.equal(jointIdentity({...source,plan_version:"other"},[receipt]),undefined)
  for(const key of ["platform_run_id","controller_run_id","experiment_id","plan_version","workflow_slug","start_event_id","team_name","device_set"])
    assert.throws(()=>read({...session,[key]:"other"}))
  assert.throws(()=>read({...session,device:{...device,display_name:device.display_name.replace("Sim 1","Sim 2")}}))
  assert.throws(()=>read({...session,source:"local_mock"}))
})

test("select a six-axis measured sample without future readings or interpolation, then retain the last reading as stale history after three seconds",()=>{
  const {samples} = read(session)
  assert.equal(jointAt(samples,Date.parse(at(250)),3000).sample,undefined)
  assert.equal(jointAt(samples,Date.parse(at(251)),3000).sample?.sequence,2)
  assert.deepEqual(measuredCarriage(samples[0]),[5,.16,1.7])
  assert.equal(jointAt(samples,Date.parse(at(500)),3000).sample?.axes.rail,-500)
  assert.equal(jointAt(samples,Date.parse(at(750)),3000).sample?.axes.rail,0)
  assert.equal(jointAt(samples,Date.parse(at(3750)),3000).current,false)
  assert.equal(jointAt(samples,Date.parse(at(5000)),3000).sample?.sequence,3)
  assert.equal(measuredCarriage({...samples[0],axes:{...joints,rail:510}}),null)
  const stopped = read({...session,status:"scope_lost"}).samples
  assert.equal(jointAt(stopped,Date.parse(at(1001)),3000).current,false)
})

test("ignore an empty subscription and reject incomplete axes, wrong clocks and colliding incompatible sessions",()=>{
  assert.deepEqual(read({...session,samples:[]}).samples,[])
  const row = session.samples[0]
  for(const sample of [{...row,received_at:at(150)}, {...row,received_at:at(10001)}, {...row,sensor_at:at(250)},
    {...row,joints:{}}, {...row,joints:{...joints,elbow:NaN}}, {...row,sequence:0}])
    assert.throws(()=>read({...session,samples:[sample]}))
  const other = {...session,session_id:"fixture-other",samples:[{...row,joints:{...joints,rail:123}}]}
  assert.throws(()=>jointSeries({sessions:[session,other]},identity))
})

test("a stale sample cannot restore an older named robot pose; later confirmed plate and carriage receipts still apply", async()=>{
  const {reconcileJointFrame} = await import("./joint-frame")
  const {selectWorkcell,createWorkcell} = await import("../../src/workcell")
  const sample = read(session).samples[0]
  const frame = selectWorkcell(createWorkcell("fixture","platform"), {nowMs:sample.time})
  const evidence = {atMs:sample.time-20,eventId:"older",sequence:1,evidenceIds:["older"]}
  const observed = {...frame,robot:{status:"observed" as const,location:"IN_1",samples:[{location:"IN_1",atMs:evidence.atMs}],
    lastObserved:{...evidence,location:"IN_1"}},
    resources:[{key:"robot.pose",value:"SAFE_IN_1",status:"observed",evidence},
      {key:"bioshake.clamp",value:"secured",status:"observed",evidence}]}
  const stale = reconcileJointFrame(observed,sample)
  assert.equal(stale.robot.location,null)
  assert.equal(stale.resources?.[0].value,null)
  assert.equal(stale.resources?.[1].value,"secured")
  const newPose = {...observed,robot:{...observed.robot,lastObserved:{...observed.robot.lastObserved,atMs:sample.time+1}}}
  assert.equal(reconcileJointFrame(newPose,sample).robot.location,"IN_1")
})
