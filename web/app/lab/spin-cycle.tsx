"use client"

import {useId} from "react"
import {ChevronDown, Play} from "lucide-react"
import type {SpinInterval} from "./spin-playback"
import css from "./spin-cycle.module.css"

const name=(cycle:SpinInterval)=>cycle.model==="hettich" ? "Hettich SBS 300" : "Agilent VSpin"

type CycleProps={
  cycles:readonly SpinInterval[]
  now:number
  selected?:number|null
  select:(sequence:number|null)=>void
  replay:(start:number,end:number)=>void
}

export function SpinCycle({cycles,now,selected,select,replay}:CycleProps){
  const prefix=useId()
  if(!cycles.length)return null
  const active=cycles.find(c=>c.start<=now && now<c.confirmedAt)
  const open=selected===undefined ? (active ?? cycles[0]).startSequence : selected
  return <section id="centrifuge-cycles" className={css.cycles} aria-label="Recorded centrifuge cycles">
    <header><h2>Centrifuge cycles</h2><span>{cycles.length} recorded</span></header>
    {cycles.map(c=>{
      const expanded=open===c.startSequence
      const title=name(c), duration=c.end-c.start, elapsed=Math.max(0,Math.min(duration,now-c.start))
      const stages=[["Spin command started",c.start],["Command returned",c.end],["Standstill confirmed",c.confirmedAt]] as const
      const current=stages.findLastIndex(([,time])=>now>=time)
      const id=prefix+c.startSequence
      return <article key={c.startSequence}>
        <h3><button type="button" className={css.row} aria-expanded={expanded} aria-controls={id} onClick={()=>select(expanded ? null : c.startSequence)}>
          <time dateTime={c.startUtc}>{c.startUtc.slice(11,19)} UTC</time>
          <strong>{title}</strong><span>{c.plates.join(" + ")}</span>
          <span>{c.measuredSeconds.toFixed(3)} s</span><ChevronDown size={16}/>
        </button></h3>
        <div id={id} hidden={!expanded}>{expanded && <div className={css.cycle}>
          <div className={css.cutaway} aria-hidden="true"><div className={css.rotor} style={{transform:`rotate(${(elapsed/20000)*360}deg)`}}>
            <i/><span/><i/></div><small>Schematic rotor</small></div>
          <div className={css.info}>
            <ol className={css.stages}>{stages.map(([label,at],i)=><li key={label} data-reached={i<=current} aria-current={i===current ? "step" : undefined}>
              {label}<time dateTime={new Date(at).toISOString()}>{new Date(at).toISOString().slice(11,23)}</time></li>)}</ol>
            <div className={css.readout}><b>{current<0 ? "Before spin" : current===0 ? "Spin command active" : stages[current][0]}</b>
              <span>{(elapsed/1000).toFixed(1)} / {(duration/1000).toFixed(1)} s</span></div>
            <progress aria-label="Elapsed spin command interval" max={duration} value={elapsed}/>
            <div className={css.actions}><button type="button" onClick={()=>{select(c.startSequence);replay(c.start,c.confirmedAt)}}><Play size={14}/>Replay cycle</button>
              <span>{c.targetSpeed} rpm target · {c.holdSeconds} s {c.model==="hettich" ? "hold at target" : "requested"}{c.rcf!==null && " · "+c.rcf+" × g target"}</span>
              <details><summary>Cycle evidence</summary>
                <p>{c.device} · {c.model==="hettich" ? "Opposite rotor positions" : "Opposite buckets"}.
                  SDK operation #{c.startSequence}–#{c.endSequence}. Standstill #{c.standstillSequence}. Plate receipts #{c.sequences.join(" and #")}.</p>
                <p>{c.startUtc} to {c.endUtc}. Rotor speed and angular position were unmeasured.</p></details></div>
          </div></div>}</div>
      </article>
    })}
  </section>
}
