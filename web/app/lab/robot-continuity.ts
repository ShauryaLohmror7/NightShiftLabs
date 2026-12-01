import {samplePosition} from "../../src/workcell"
import {carriageAnchor} from "./geometry"
import {measuredCarriage, type JointSample} from "./joint-reading"
import type {Frame} from "./projection"
import type {TimedRoute} from "./route-continuity"

export function robotDisplay(frame:Frame | undefined, now:number, reducedMotion:boolean, sample?:JointSample, fresh=false, route?:TimedRoute | null) {
  const named=frame?.robot.lastObserved
  const invalid=frame?.connection==="invalid" ? Infinity : (frame?.robotInvalidatedAtMs ?? -Infinity)
  const stationTime=named && named.atMs>invalid ? named.atMs : -Infinity
  const railTime=sample && sample.time>invalid ? sample.time : -Infinity
  if(route && (route.startAt ?? now)>invalid && !(sample && fresh && railTime>=stationTime) &&
      (route.heldAt===undefined || Math.max(railTime,stationTime)<route.heldAt &&
        !(named && Number.isFinite(stationTime) && route.endSequence!==undefined && named.sequence>=route.endSequence))) {
    return {kind:"route" as const, route, time:route.heldAt ?? now, stale:route.heldAt!==undefined}
  }
  if(sample && Number.isFinite(railTime) && railTime>=stationTime) {
    let point=measuredCarriage(sample)
    const previous=sample.previousRail
    // A short display-only transition starts after receipt. Never project past the newest reading.
    const duration=previous ? Math.min(150,sample.time-previous.time) : 0
    const elapsed=now-sample.time
    const easing=Boolean(point && previous && Math.abs(previous.value)<=500 && duration>0 &&
      sample.time-previous.time<=3000 && fresh && !reducedMotion && elapsed>=0 && elapsed<duration)
    if(easing && previous && point) {
      const t=elapsed/duration, weight=t*t*(3-2*t)
      point=[(-previous.value/100)*(1-weight)+point[0]*weight,point[1],point[2]]
    }
    return {kind:"rail" as const, point, time:railTime, stale:!fresh, sample, easing}
  }
  if(named && frame && Number.isFinite(stationTime)) {
    const current=samplePosition(frame.robot,carriageAnchor,now,{reducedMotion})
    const point=current ?? carriageAnchor(named.location)
    if(point) return {kind:"station" as const, point, time:stationTime, stale:!current, named}
    return {kind:"unlocated" as const, named, time:stationTime, stale:frame.robot.status!=="observed"}
  }
  return {kind:"unknown" as const}
}

export function ageLabel(time:number,now:number) {
  const seconds=Math.max(0,(now-time)/1000)
  return seconds<60 ? seconds.toFixed(1)+" s" : seconds<3600 ? Math.floor(seconds/60)+" min" : Math.floor(seconds/3600)+" h"
}
