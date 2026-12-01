import type { WashCheck } from "../../app/wash-finding"
import { request } from "./transport"
import { wire } from "./wire"
import type { ExecutionEvent } from "./contracts.generated"

type Fields = Record<string,unknown>
export type Observation = Fields & {kind:string;sequence:number;observed_at:string}
export type PlatformCapture = {
  wash_check?:WashCheck|null;status:string;verification:string;plan_version:string|null; reported_result:Fields|null;
  start_time:string|null;end_time:string|null;duration_s:number|null;
  events:ExecutionEvent[];timeline:Observation[]
}
const object = (v:unknown):v is Fields=>!!v && typeof v==="object" && !Array.isArray(v)
export function platformCapture(level:string,id:string,signal:AbortSignal){
  return request("/api/levels/"+encodeURIComponent(level)+"/captures/"+encodeURIComponent(id), (v):PlatformCapture=>{
    if(!object(v) || v.source!=="platform" || v.platform_run_id!==id || String(v.level)!==level ||
      typeof v.status!=="string" || typeof v.verification!=="string" ||
      !(v.plan_version===null || typeof v.plan_version==="string") ||
      !(v.reported_result===null || object(v.reported_result)) || !Array.isArray(v.events)) throw Error("Invalid platform recording.")
    const timeline=v.timeline??[]
    if(!Array.isArray(timeline) || !timeline.every(row=>object(row) && typeof row.kind==="string" &&
      typeof row.observed_at==="string" && Number.isSafeInteger(row.sequence))) throw Error("Invalid recorded observations.")
    return {wash_check:v.wash_check as WashCheck|null|undefined,status:v.status,verification:v.verification,plan_version:v.plan_version,reported_result:v.reported_result,
      start_time:typeof v.start_time==="string" ? v.start_time : null, end_time:typeof v.end_time==="string" ? v.end_time : null,
      duration_s:typeof v.duration_s==="number" && Number.isFinite(v.duration_s) ? v.duration_s : null,
      events:v.events.map(wire("ExecutionEvent")),timeline:timeline as Observation[]}
  },{signal})
}
