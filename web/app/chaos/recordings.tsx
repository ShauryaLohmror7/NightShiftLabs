"use client"

import Link from "next/link"
import {useEffect,useState} from "react"
import {Activity, ArrowUpRight, CircleAlert, Database, ListTree, Radio, ShieldCheck} from "lucide-react"
import {practices, readPractice, type Practice} from "../../src/client/practice"
import {request} from "../../src/client/transport"
import type {PlatformCapture} from "../../src/client/platform-capture"
import {FaultTrace, human, TraceTime} from "./trace"
import css from "./trace.module.css"
import styles from "./chaos.module.css"

type CaptureLink = {level:number; id:string; title:string; status:string}
function failedRuns(input: unknown):CaptureLink[] {
  if(!input || typeof input!=="object" || !("levels" in input) || !Array.isArray(input.levels)) throw Error("Benchmark register unavailable.")
  return input.levels.flatMap(level=>{
    if (!Number.isInteger(level?.level) || !Array.isArray(level.captures) || typeof level.title!=="string") return []
    return level.captures.flatMap((run:Record<string,unknown>)=>
      run?.source==="platform" && typeof run.status==="string" && ["failed","stopped","blocked"].includes(run.status) && typeof run.platform_run_id==="string" ?
        [{level:level.level,id:run.platform_run_id,title:level.title,status:run.status}] : [])
  })
}

export function Recordings(){
  const [practice,setPractice] = useState<Practice|null>()
  const [failures,setFailures] = useState<CaptureLink[]>([])
  const [error,setError] = useState("")
  useEffect(()=>{
    const controller = new AbortController()
    const {signal} = controller
    practices(signal).then(async rows=>rows.length ? readPractice(rows[0].practice_run_id,signal) : null)
      .then(value=>{if(!signal.aborted)setPractice(value)}).catch(()=>{if(!signal.aborted)setPractice(null)})
    request("/api/levels",failedRuns,{signal}).then(value=>{if(!signal.aborted)setFailures(value)})
      .catch(()=>{if(!signal.aborted)setError("Published platform cases could not be loaded.")})
    return ()=>controller.abort()
  },[])
  return <>
    {practice ? <FaultTrace key={practice.practice_run_id} report={practice.stress} events={practice.trial_events} mode="recording"/> :
      <p className={styles.plan} role="status">{practice===null ? "No recorded local fault trials are available. Select a local plan to run a stress test." : "Reading recorded fault trials…"}</p>}
    <section className={styles.library}><h2>Case recordings</h2><div>
      {practice && <Link href={"/chaos?practice="+encodeURIComponent(practice.practice_run_id)}><Database/><span><b>{practice.title}</b><small>Recorded local rehearsal · {practice.stress.scenarios.length} scenarios</small></span><ArrowUpRight/></Link>}
      {failures.map(item=><Link key={item.id} href={"/chaos?"+new URLSearchParams({level:String(item.level),capture:item.id})}><CircleAlert/><span>
        <b>Level {item.level} · {item.title}</b><small>UniteLabs recording · {human(item.status)}</small></span><ArrowUpRight/></Link>)}
    </div>{error && <p role="status">{error}</p>}</section>
  </>
}

export function PlatformTrace({record,id,level}:{record:PlatformCapture;id:string;level:string}) {
  const native = new Set(record.timeline.map(row=>row.sequence))
  const rows = [
    ...record.timeline.map(row=>({key:"controller/"+row.sequence,kind:row.kind,time:String(row.logged_at ?? row.observed_at),data:row as Record<string,unknown>})),
    ...record.events.filter(e=>typeof e.payload.controller_sequence!=="number" || !native.has(e.payload.controller_sequence))
      .map(e=>({key:e.event_id,kind:e.kind,time:e.timestamp,data:e.payload as Record<string,unknown>})),
  ].sort((a,b)=>Date.parse(a.time)-Date.parse(b.time))
  const isFault = (row:typeof rows[number])=>/fault|recover|error|fail|retry|escalat|crash|aborted|cancelled/i.test(row.kind+" "+String(row.data.status??""))
  const anomalies = rows.filter(isFault)
  const [selected,setSelected] = useState<string>()
  const active = rows.find(row=>row.key===selected) ?? anomalies[0] ?? rows.at(-1)
  const state = (row:typeof rows[number])=> typeof row.data.status==="string" ? human(row.data.status.toLowerCase()) : human(row.kind)
  return <section className={css.console} aria-label="Published platform fault trace">
    <div className={css.banner}><span className={css.kicker}><Radio/> UniteLabs controller</span><span className={css.source}><i/>Platform recording</span></div>
    <div className={css.consoleHeading}><div><h2>Incident trace</h2><p>Level {level} · {human(record.status)} run</p></div>
      <dl className={css.stats}><div><dt>Observations</dt><dd>{rows.length}</dd></div><div><dt>Fault or recovery</dt><dd>{anomalies.length}</dd></div></dl></div>
    {active ? <div className={css.instrument}><div className={css.cases}><h3><ListTree/> Controller timeline</h3><label className={css.mobileChoice}>Selected observation<select value={active.key} onChange={event=>setSelected(event.target.value)}>
        {rows.map(row=><option key={row.key} value={row.key}>{state(row)} · {row.time.slice(11,19)}</option>)}</select></label>{rows.map(row=>
      <button type="button" className={css.caseButton} aria-pressed={row===active} onClick={()=>setSelected(row.key)} key={row.key}>
        <span className={css.caseIcon}>{isFault(row) ? <CircleAlert/> : <Activity/>}</span><span><b>{state(row)}</b><small><TraceTime time={row.time}/></small></span></button>)}</div>
      <div className={css.detail}><div className={css.detailHeader}><div><span className={css.kicker}>Recorded observation</span><h3>{state(active)}</h3></div><ShieldCheck/></div>
      <div className={css.observation} key={active.key}><span><Radio/><TraceTime time={active.time}/></span><h4>{human(active.kind)}</h4>
        <pre>{JSON.stringify(active.data,null,2)}</pre></div>
      {!anomalies.length && <p className={css.empty}>This capture has no recorded fault or recovery event.</p>}
      <details className={css.refs}><summary>Platform run identity</summary><code>{id}</code></details></div></div> :
      <p className={css.empty}>The platform export contains no timeline observations.</p>}
  </section>
}
