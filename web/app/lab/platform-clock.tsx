"use client"

import {useEffect,useState} from "react"
import type {GanttItem} from "../schedule/capture-gantt"
import css from "./platform-clock.module.css"

export type ClockMode = "playing" | "paused" | "latest"

function duration(ms:number){
  const seconds=Math.floor(Math.max(0,ms)/1000)
  const pad=(n:number)=>String(n).padStart(2,"0")
  const hours=Math.floor(seconds/3600)
  return (hours ? hours+":" : "")+pad(Math.floor(seconds/60)%60)+":"+pad(seconds%60)
}

function ObservationAge({at}:{at:number}){
  const [wall,setWall]=useState<number>()
  useEffect(()=>{
    const tick=()=>setWall(Date.now())
    tick()
    const timer=setInterval(tick,1000)
    return ()=>clearInterval(timer)
  },[])
  return <span>{wall===undefined || wall<at ? "Latest observation" : "Last observation "+duration(wall-at)+" ago"}</span>
}

export function PlatformClock({items,at,mode}:{items:GanttItem[];at?:number;mode:ClockMode}){
  const bounds=items.find(i=>i.lane==="Platform clock" && (i.name==="Workflow execution" || i.name==="Workflow start"))
  if(!bounds || at===undefined || !Number.isFinite(at))return null
  const start=bounds.start.at, end=bounds.end?.at
  const state=items.findLast(i=>i.lane==="Controller state" && i.start.at<=at)
  const before=at<start, ended=end!==undefined && at>=end
  const elapsed=Math.max(0,Math.min(at,end ?? at)-start)
  const handDegrees=(Math.floor(elapsed/1000)%60)*6
  const basis=mode==="playing" ? "Replay" : mode==="paused" ? "Replay paused" : "Last reported"
  const prior=state?.name.toLowerCase().replaceAll("_"," ")
  const status=before ? "Before platform start" : ended ? "Recorded end" : prior ?? "Workflow time"
  return <div className={css.clock} role="group" aria-label="Platform workflow clock"
    title={"Elapsed from UniteLabs start_time. "+(mode==="latest" ? "Through the latest observation." : "Follows the replay playhead.")}>
    <svg aria-hidden="true" viewBox="0 0 32 32" width="32" height="32">
      <circle cx="16" cy="16" r="13.5"/><path d="M16 4v2m12 10h-2M16 28v-2M4 16h2"/>
      <path className={css.hand} d="M16 16V7" transform={`rotate(${handDegrees} 16 16)`}/>
      <circle className={css.pin} cx="16" cy="16" r="1.5"/>
    </svg>
    <div><small>Platform clock</small><span className={css.readout} role="timer" aria-label="Workflow elapsed time">{duration(elapsed)}</span></div>
    <div className={css.context}><strong>{status}</strong>
      {mode==="latest" && !ended ? <ObservationAge at={at}/> : <span>{basis}</span>}
    </div>
  </div>
}
