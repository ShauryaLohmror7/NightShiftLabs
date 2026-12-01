"use client"

import {useMemo} from "react"
import {FlaskConical, Play} from "lucide-react"
import type {ExecutionEvent} from "../../src/client/contracts.generated"
import styles from "./midnight-readout.module.css"

type Mark={sequence:number;timestamp:string}
type Wells={A2:number;H11:number}
type Position=Mark & {station:string}
type Decision=Mark & {classification:"ACCEPTED"|"REVIEW_REQUIRED";destination:string;mean:number;wells:Wells}
type Snapshot={sample?:Mark & {wells:Wells};decision?:Decision;withheld?:Mark & {reason:string};location?:Position;cleanup?:Mark;conflict?:boolean}
const map=(v:unknown):v is Record<string,unknown>=>!!v && typeof v==="object"&&!Array.isArray(v)
const finite=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)
const wells=(v:unknown):Wells|undefined=>map(v)&&Object.keys(v).length===2&&finite(v.A2)&&finite(v.H11)?{A2:v.A2,H11:v.H11}:undefined
const same=(a:Wells,b:Wells)=>a.A2===b.A2 && a.H11===b.H11
const plausible=(actual:number,expected:number)=>Math.abs(actual-expected)<=Math.max(1e-12,Math.abs(expected)*1e-12)
const outputs=new Set(["OUT_1","OUT_2"])
const stations=new Set(["IN_1","BIOSHAKE","READER",...outputs])

// Only the selected public prefix may establish a fact. Importer metadata,
// destination requests and the report summary do not move the playhead.
export function midnightAt(events:readonly ExecutionEvent[],sequence:number,run:string,version:string):Snapshot {
  const view:Snapshot={}
  let previous=0
  for(const event of events){
    if(event.sequence>sequence)break
    if(event.source!=="platform" || event.run_id!==run || event.plan_version!==version || event.sequence<=previous)return {conflict:true}
    previous=event.sequence
    const {payload:p,kind,action_id:action,plate_id:plate,device_id:device}=event
    const mark={sequence:event.sequence,timestamp:event.timestamp}
    if(kind==="workcell.inventory.confirmed" && action==="setup" && map(p.plate_locations) && p.plate_locations.P1==="IN_1"){
      view.location={...mark,station:"IN_1"}
    }
    if(kind==="instrument.measurement" && p.wavelength_nm===492 && /^Infinite 200 Pro - Sim (?:[1-9]|10)$/.test(device??"")){
      const values=wells(p.readings)
      if(values && view.sample && !same(view.sample.wells,values))view.conflict=true
      else if(values)view.sample={...mark,wells:values}
    }
    if(kind==="midnight.qc.withheld" && plate==="P1" && action==="classify"){
      if(view.decision || p.status!=="attention_required" || p.readings!==null || p.mean_od!==null || p.final_station!==null || p.classification!==null)view.conflict=true
      else view.withheld={...mark,reason:typeof p.reason==="string"?p.reason:"Reader evidence unavailable."}
    }
    if(kind==="midnight.qc.classified" && plate==="P1" && action==="classify"){
      const values=wells(p.readings), mean=values && (values.A2/2+values.H11/2)
      const accepted=values && values.A2<=0.005 && values.H11<=0.005
      const classification=accepted?"ACCEPTED":"REVIEW_REQUIRED", destination=accepted?"OUT_1":"OUT_2"
      if(!values || mean===undefined || !finite(p.mean_od) || !plausible(p.mean_od,mean) || p.status!=="classified" ||
        p.classification!==classification || p.final_station!==destination || view.withheld || (view.decision && !same(view.decision.wells,values)))view.conflict=true
      else view.decision={...mark,classification,destination,mean:p.mean_od,wells:values}
    }
    if(["plate.location.uncertain","workcell.transfer.uncertain"].includes(kind) && plate==="P1"){
      delete view.location; delete view.cleanup
    }
    if(kind==="plate.location.observed" && plate==="P1" && /^PF400 750 mm, extended reach, on rail - Sim (?:[1-9]|10)$/.test(device??"")
      && typeof p.from==="string" && stations.has(p.from) && typeof p.to==="string" && stations.has(p.to) && p.mover==="robot"){
      if(outputs.has(p.to) && (p.from!=="READER" || action!=="transfer-3"))view.conflict=true
      else {
        if(p.to!==view.location?.station)delete view.cleanup
        view.location={...mark,station:p.to}
      }
    }
    if(kind==="workcell.inventory.completed" && plate==="P1" && action==="cleanup" && map(p.resources) && map(p.plate_locations)){
      const final=p.plate_locations.P1
      if(typeof final==="string" && outputs.has(final) && view.location?.station===final && view.decision?.destination===final &&
        !view.withheld && p.resources["reader.carrier"]==="retracted" && p.resources["bioshake.clamp"]==="released" &&
        p.resources["bioshake.idle"]===true && p.resources["robot.pose"]==="SAFE_"+final)view.cleanup=mark
    }
  }
  if(view.sample && view.decision && !same(view.sample.wells,view.decision.wells))view.conflict=true
  if(view.location && outputs.has(view.location.station) && view.decision && view.location.station!==view.decision.destination)view.conflict=true
  return view
}

function Evidence({mark}:{mark:Mark}){
  return <small title={mark.timestamp}>#{mark.sequence} · <time dateTime={mark.timestamp}>{mark.timestamp.slice(11,23)} UTC</time></small>
}

export function MidnightReadout({events,sequence,run,version,replay}:{events:readonly ExecutionEvent[];sequence:number;run:string;version:string;replay:()=>void}){
  const view=useMemo(()=>midnightAt(events,sequence,run,version),[events,sequence,run,version])
  const acquisition=view.sample ?? view.decision
  const final=view.location && outputs.has(view.location.station) ? view.location : undefined
  return <section className={styles.panel} aria-label="Midnight Express QC at playhead">
    <div className={styles.head}><div><span className={styles.label}><FlaskConical size={14}/> Midnight Express</span><h2>Quality control</h2></div>
      <button type="button" onClick={replay} disabled={!events.length}><Play size={14}/> Replay QC sequence · 16×</button></div>
    <p className={styles.note}>Starts at the first recorded event and includes operator waits at 16×.</p>
    {view.conflict ? <p role="status">Conflicting QC or placement receipts at this playhead. Inspect the event evidence.</p> :
    <div className={styles.grid}><div><h3>Reader acquisition</h3>{acquisition ? <><b>A2 · {acquisition.wells.A2} OD</b><b>H11 · {acquisition.wells.H11} OD</b>
      <p>Acceptance limit ≤ 0.005 OD in each well at 492 nm.</p>{!view.sample && <p>Values reported in the QC decision.</p>}<Evidence mark={acquisition}/></> : <p>Awaiting a reader measurement.</p>}</div>
      <div><h3>QC decision</h3>{view.withheld ? <><b>Sorting withheld</b><p>{view.withheld.reason}</p><Evidence mark={view.withheld}/></> : view.decision ? <>
        <b>{view.decision.classification}</b><p>Mean {view.decision.mean} OD · selected destination {view.decision.destination}</p>
        <Evidence mark={view.decision}/></> : <p>Awaiting the classification receipt.</p>}</div>
      <div><h3>Confirmed placement</h3>{final ? <><b>P1 at {final.station}</b><Evidence mark={final}/></> :
        <p>{view.location?"Last confirmed at "+view.location.station+".":"Plate position unavailable."} Awaiting an output placement.</p>}</div>
      <div><h3>Final workcell state</h3>{view.cleanup ? <><b>Cleanup confirmed</b><p>Carrier retracted · shaker idle and released · arm safe at {final?.station}</p>
        <Evidence mark={view.cleanup}/></> : <p>Awaiting the cleanup receipt.</p>}</div></div>}
  </section>
}
