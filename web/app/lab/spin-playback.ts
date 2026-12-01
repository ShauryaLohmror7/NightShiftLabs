import type {ExecutionEvent} from "../../src/client/contracts.generated"

type RecordMap = Record<string,unknown>
const object = (v:unknown):v is RecordMap => !!v && typeof v==="object" && !Array.isArray(v)
const finite = (v:unknown):v is number => typeof v==="number" && Number.isFinite(v)
function model(device:unknown) {
  if(typeof device!=="string")return
  if(/^SBS 300 Robotic - Sim (?:[1-9]|10)$/.test(device))return "hettich"
  if(/^Microplate Centrifuge - Sim (?:[1-9]|10)$/.test(device))return "vspin"
}

function clock(value:unknown){
  if(typeof value!=="string" || !/(?:Z|[+-]\d\d:\d\d)$/.test(value))return NaN
  const ms=Date.parse(value), fraction=value.match(/\.(\d+)(?:Z|[+-])/)
  return ms+(fraction ? Number("0."+fraction[1].slice(3)) || 0 : 0)
}

export type SpinInterval = {
  start:number; end:number; startUtc:string; endUtc:string; measuredSeconds:number; confirmedAt:number; startSequence:number; endSequence:number; standstillSequence:number
  model:"hettich"|"vspin"; device:string; plates:[string,string]; sequences:[number,number]; rcf:number|null; targetSpeed:number; holdSeconds:number
}

type Span = {first:ExecutionEvent; last:ExecutionEvent}

// The target speed belongs to the dispatched settings. Only the timestamps of
// the acknowledged start-to-standstill command are available as motion evidence.
export function spinIntervals(events:readonly ExecutionEvent[]):SpinInterval[]{
  const id=events[0]
  if(!id || id.source!=="platform" || events.some(e=>e.source!==id.source || e.run_id!==id.run_id || e.plan_version!==id.plan_version))return []
  const pending=new Map<string,ExecutionEvent|null>(), spans:Span[]=[]
  for(const [i,e] of events.entries()){
    if(i>0 && e.sequence!==events[i-1].sequence+1)pending.clear()
    const instrument=model(e.device_id)
    if(!instrument || !e.device_id || e.payload.operation!==(instrument==="hettich" ? "configure and spin to standstill" : "spin balanced buckets"))continue
    if(e.kind==="instrument.operation.started")pending.set(e.device_id,pending.has(e.device_id) ? null : e)
    if(e.kind==="instrument.operation.completed" || e.kind==="instrument.operation.interrupted"){
      const first=pending.get(e.device_id)
      if(first && e.kind==="instrument.operation.completed")spans.push({first,last:e})
      pending.delete(e.device_id)
    }
  }
  const result:SpinInterval[]=[]
  for(const {first,last} of spans){
    const instrument=model(first.device_id)!
    const hettich=instrument==="hettich"
    const slot=(e:ExecutionEvent,n:number)=>hettich ? e.payload.position==="HETTICH_POSITION_"+n : e.payload.bucket==="VSPIN_BUCKET_"+n
    const records=events.filter(e=>e.kind==="plate.spin.observed" && e.device_id===first.device_id &&
      e.sequence>last.sequence && clock(first.timestamp)<=clock(e.payload.started_at) &&
      clock(e.payload.started_at)<clock(e.payload.ended_at) && clock(e.payload.ended_at)<=clock(last.timestamp))
    if(records.length!==2)continue
    const a=records.find(e=>slot(e,1)), b=records.find(e=>slot(e,2))
    if(!a?.plate_id || !b?.plate_id || a.plate_id===b.plate_id || a.plate_id!==b.payload.partner ||
      b.plate_id!==a.payload.partner || a.payload.started_at!==b.payload.started_at || a.payload.ended_at!==b.payload.ended_at)continue
    let targetSpeed:unknown, hold:unknown, rcf:number|null=null
    if(hettich){
      const settings=a.payload.settings, paired=b.payload.settings
      if(!object(settings) || !object(paired) || Object.keys(settings).length!==Object.keys(paired).length ||
        Object.entries(settings).some(([k,v])=>v!==paired[k]) || !finite(settings.rcf) || settings.rcf<=0 ||
        settings.rcf>4615 || settings.time_at_speed!==true)continue
      rcf=settings.rcf; targetSpeed=settings.target_speed; hold=settings.runtime_s
    }else{
      if(a.payload.speed_rpm!==b.payload.speed_rpm || a.payload.duration_s!==b.payload.duration_s)continue
      targetSpeed=a.payload.speed_rpm; hold=a.payload.duration_s
    }
    if(!finite(targetSpeed) || targetSpeed<(hettich ? 50 : 1) || targetSpeed>(hettich ? 6300 : 1875) || !finite(hold) || hold<=0)continue
    const until=Math.max(a.sequence,b.sequence)
    const segment=events.filter(e=>e.sequence>=first.sequence && e.sequence<=until)
    if(segment.some((e,i)=>e.sequence!==first.sequence+i) || segment.length!==until-first.sequence+1)continue
    const standstill=instrument+".standstill"
    const observed=segment.filter(e=>e.device_id===first.device_id && e.kind==="workcell.resources.observed" &&
      e.sequence>last.sequence && e.sequence<Math.min(a.sequence,b.sequence) && object(e.payload.resources) && standstill in e.payload.resources)
    if(observed.length!==1)continue
    const resources=observed[0].payload.resources as RecordMap
    if(resources[standstill]!==true || (!hettich && resources["vspin.homed"]!==true))continue
    const logs=[first,last,observed[0],a,b].map(e=>e.payload.log_id)
    if(logs.some(log=>typeof log!=="string" || !log) || new Set(logs).size!==logs.length)continue
    const start=Math.floor(clock(a.payload.started_at)), end=Math.floor(clock(a.payload.ended_at)), confirmedAt=Math.floor(clock(observed[0].timestamp))
    if(!finite(confirmedAt) || confirmedAt<end)continue
    // Playback preserves controller order when late logs carry an earlier UTC.
    // Offer a clip only when its commands can be located on that same clock.
    if(events.some(e=>(e.sequence<=first.sequence && Math.floor(clock(e.timestamp))>start) ||
      (e.sequence<=observed[0].sequence && Math.floor(clock(e.timestamp))>confirmedAt)))continue
    const startUtc=String(a.payload.started_at), endUtc=String(a.payload.ended_at)
    result.push({start,end,startUtc,endUtc,measuredSeconds:(clock(endUtc)-clock(startUtc))/1000,confirmedAt,model:instrument,device:first.device_id!,plates:[a.plate_id,b.plate_id],sequences:[a.sequence,b.sequence],
      startSequence:first.sequence,endSequence:last.sequence,standstillSequence:observed[0].sequence,rcf,targetSpeed,holdSeconds:hold})
  }
  return result
}
