"use client"

import {useMemo,useState} from "react"
import {CircleDot, Play} from "lucide-react"
import type {ExecutionEvent} from "../../src/client/contracts.generated"
import {spinIntervals,type SpinInterval} from "./spin-playback"
import css from "./spin-cycle.module.css"

const name=(cycle:SpinInterval)=>cycle.model==="hettich" ? "Hettich SBS 300" : "Agilent VSpin"

export function SpinCycle({events,now,replay}:{events:readonly ExecutionEvent[];now:number;replay:(start:number,end:number)=>void}){
  const intervals=useMemo(()=>spinIntervals(events),[events])
  const [chosen,setChosen]=useState<number>()
  const activeCycle=intervals.find(item=>now>=item.start && now<item.end)
  const cycle=intervals.find(item=>item.startSequence===chosen) ?? activeCycle ?? intervals[0]
  if(!cycle)return null
  const title=name(cycle)
  const duration=cycle.end-cycle.start, elapsed=Math.max(0,Math.min(duration,now-cycle.start))
  const active=now>=cycle.start && now<cycle.end, done=now>=cycle.confirmedAt
  const state=active ? "Spin command active" : done ? "Standstill confirmed" : now>=cycle.end ? "Command returned" : "Before spin"
  const rotation=active ? (elapsed/20000)*360 : 0
  return <section className={css.cycles} aria-label="Recorded centrifuge cycles">
    <details open className={css.group}><summary><span>Centrifuge cycles</span><small>{intervals.length} recorded{activeCycle ? " · "+name(activeCycle)+" active" : ""}</small></summary>
      <label className={css.select}>Recorded cycle<select value={cycle.startSequence} onChange={event=>setChosen(Number(event.target.value))}>
        {intervals.map(item=><option key={item.startSequence} value={item.startSequence}>
          {name(item)} · {item.plates.join(" / ")} · {item.startUtc.slice(11,19)} UTC{activeCycle===item ? " · Active" : ""}
        </option>)}</select></label>
      <article aria-label={title+" cycle "+cycle.plates.join(" and ")} className={css.cycle} key={cycle.startSequence}>
        <div className={css.cutaway} aria-hidden="true"><div className={css.rotor} style={{transform:"rotate("+rotation+"deg)"}}>
          <i/><span/><i/></div><small>Schematic cutaway</small></div>
        <div className={css.info}><span className={css.eyebrow}><CircleDot size={14}/> SDK cycle #{cycle.startSequence}</span>
          <h3>{title}</h3><span>{cycle.plates[0]} + {cycle.plates[1]} · {cycle.model==="hettich" ? "opposite rotor positions" : "opposite buckets"}</span>
          <p>SDK command interval <b>{cycle.measuredSeconds.toFixed(3)} s</b> · {cycle.rcf!==null && <><b>{cycle.rcf} × g</b> target · </>}<b>{cycle.targetSpeed} rpm</b> setpoint</p>
          <div className={css.readout}><b>{state}</b><span>{(elapsed/1000).toFixed(1)} / {(duration/1000).toFixed(1)} s</span></div>
          <progress aria-label="Elapsed spin command interval" max={duration} value={elapsed}/>
          <div className={css.actions}><button type="button" onClick={()=>{setChosen(cycle.startSequence);replay(cycle.start,cycle.confirmedAt)}}><Play size={14}/>Replay centrifuge cycle</button>
            <details><summary>Cycle evidence</summary><p>{cycle.device}. SDK operation #{cycle.startSequence}–#{cycle.endSequence}. Standstill #{cycle.standstillSequence}.
              Plate receipts #{cycle.sequences[0]} and #{cycle.sequences[1]}. {cycle.model==="hettich" ? "Requested hold at target" : "Commanded duration"} {cycle.holdSeconds} s.</p>
              <p><time>{cycle.startUtc}</time> to <time>{cycle.endUtc}</time>. Rotor speed and angular position were unmeasured.</p></details></div>
        </div></article>
    </details>
  </section>
}
