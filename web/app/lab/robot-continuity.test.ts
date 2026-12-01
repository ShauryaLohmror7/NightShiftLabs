import assert from "node:assert/strict"
import test from "node:test"
import {readFileSync} from "node:fs"
import {createWorkcell,selectWorkcell} from "../../src/workcell"
import type {ExecutionEvent} from "../../src/client/contracts.generated"
import {robotDisplay} from "./robot-continuity"
import {retainedRoute} from "./route-continuity"
import {recordedTransfers} from "./transfer-replay"
import {indexRecording} from "./recording"

const frame=selectWorkcell(createWorkcell("fixture","platform"),{nowMs:1000})
const rail={axes:{rail:0,column:99,shoulder:45,elbow:0,wrist:0,gripper:124},utc:"2026-01-01T00:00:00Z",time:1000,session:"test",sequence:2,
  previousRail:{value:-100,time:750}}
const named={location:"IN_1",sequence:3,eventId:"named",evidenceIds:["named"],atMs:500}
const station={...frame,connection:"stale" as const,robot:{...frame.robot,lastObserved:named}}
test("expired rail and station receipts stay frozen and attributed; clear on invalidation or a new run",()=>{
  const retained=robotDisplay(station,6000,false,rail)
  assert.deepEqual(retained.point,[0,.16,1.7])
  assert.equal(retained.time,1000)
  assert.equal(retained.stale,true)
  const s=robotDisplay({...station,robot:{...station.robot,lastObserved:{...named,atMs:2000}}},6000,false,rail)
  assert.equal(s.kind,"station")
  assert.equal(s.stale,true)
  assert.equal(robotDisplay({...station,robotInvalidatedAtMs:1500},6000,false,rail).kind,"unknown")
  assert.equal(robotDisplay(frame,6000,false).kind,"unknown")
})
test("visual rail easing uses consecutive observed samples, with instant reduced-motion and stale views",()=>{
  const display=(time:number,reduce:boolean,fresh:boolean)=>robotDisplay(frame,time,reduce,rail,fresh)
  assert.equal(display(1075,false,true).point?.[0],.5)
  assert.equal(display(1075,true,true).point?.[0],0)
  assert.equal(display(1075,false,false).point?.[0],0)
  assert.equal(display(1200,false,true).point?.[0],0)
})
test("genuine L6 transfer returns one reconstructed endpoint until superseded by a station receipt",()=>{
  const file="../../../evidence/platform/level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json"
  const {events}:{events:ExecutionEvent[]}=JSON.parse(readFileSync(new URL(file,import.meta.url),"utf8"))
  const index=indexRecording({events,source:"platform",run:events[0].run_id})
  const trip=recordedTransfers(index)[0]
  assert.equal(retainedRoute(trip,trip.started-1),null)
  const retained=retainedRoute(trip,trip.ended+30)!
  assert.equal(retained.heldAt,trip.ended)
  assert.equal(robotDisplay(frame,trip.ended+30,false,undefined,false,retained).stale,true)
  const after=index.entries.findIndex(e=>e.event?.sequence===trip.placementSequence+1)
  const at=new Date(index.times[after]).getTime()
  const confirmed=selectWorkcell(index.stateAt(after),{nowMs:at,replay:true})
  const later=robotDisplay(confirmed,at,false,undefined,false,retained)
  assert.equal(later.kind,"station")
})
