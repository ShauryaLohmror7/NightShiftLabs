import type {ExecutionEvent} from "../../src/client/contracts.generated"

type Window = {start:number;end:number;first:number;last:number;device:string}
export type ShakeInterval = {start:number;end:number;rpm:number;sequence:number;startSequence:number}
export type ShakeCue = {phase:number;rpm:number;sequence:number}

const isShaker=(name:unknown)=>typeof name==="string" && /^(?:bioshake|bioshake 3000-t elm - sim (?:10|[1-9]))$/i.test(name)
const millis=(value:unknown)=>typeof value==="string" && /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? Date.parse(value) : NaN

// Pair the SDK call to the phase's returned times and setpoint. A request alone
// cannot establish a completed mix. An ambiguous run or window supplies no cue.
export function shakeIntervals(events:readonly ExecutionEvent[]):ShakeInterval[] {
  const identity=events[0]
  if (!identity || identity.source!=="platform" || events.some(e=>e.source!==identity.source ||
      e.run_id!==identity.run_id || e.plan_version!==identity.plan_version)) return []
  const starts=new Map<string,ExecutionEvent>()
  const windows:Window[]=[]
  const claims:ShakeInterval[]=[]
  for(let i=0;i<events.length;i++){
    const e=events[i]
    if(i>0 && e.sequence!==events[i-1].sequence+1) starts.clear()
    if (!isShaker(e.device_id)) continue
    const device=e.device_id!
    if(e.payload.operation==="timed shake"){
      if(e.kind==="instrument.operation.started") starts.set(device,e)
      else {
        const first=starts.get(device)
        if(first && e.kind==="instrument.operation.completed")
          windows.push({device,start:millis(first.timestamp),end:millis(e.timestamp),first:first.sequence,last:e.sequence})
        starts.delete(device)
      }
    }
    if(e.kind!=="device.operation.completed") continue
    const start=millis(e.payload.started_at),end=millis(e.payload.ended_at),rpm=e.payload.speed_rpm
    if(!Number.isFinite(start) || !Number.isFinite(end) || end<=start || typeof rpm!=="number" ||
      !Number.isInteger(rpm) || rpm<100 || rpm>2500) continue
    const matches=windows.filter(w=>w.start<=start && w.end>=end && w.last<e.sequence &&
      (device.toLowerCase()==="bioshake" || w.device===device))
    if(matches.length===1) claims.push({start,end,rpm,sequence:e.sequence,startSequence:matches[0].first})
  }
  return claims.filter(c=>claims.filter(other=>other.startSequence===c.startSequence).length===1)
}

export function shakeCueAt(intervals:readonly ShakeInterval[], clock:number):ShakeCue|undefined {
  const matches=intervals.filter(s=>s.start<=clock && clock<s.end)
  if(matches.length!==1) return
  const {start,rpm,sequence}=matches[0]
  return {phase:2*Math.PI*(((clock-start)*rpm/60000)%1),rpm,sequence}
}
