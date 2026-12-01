"use client"

import Link from "next/link"
import {useEffect,useState} from "react"
import {request} from "../src/client/transport"

type Run = {level:number;title:string;id:string;status:string;verified:string;at:string}
export function LandingRuns(){
  const [runs,setRuns]=useState<Run[]>([])
  useEffect(()=>{
    const controller=new AbortController()
    let timer:ReturnType<typeof setTimeout>
    async function read(){
      try {
        const records=await request("/api/levels",v=>{
          if(!v || typeof v!=="object" || !("levels" in v) || !Array.isArray(v.levels)) throw Error("Register unavailable")
          const entries:Run[]=[]
          for(const row of v.levels){
            for(const run of row.captures??[]){
              if(run?.source==="platform" && typeof run.platform_run_id==="string"){
                entries.push({level:row.level,title:row.title,id:run.platform_run_id,status:run.status,
                  at:run.event_window?.latest_at??"",verified:run.verification})
              }
            }
          }
          return entries.sort((a,b)=>b.at.localeCompare(a.at)).slice(0,3)
        },{signal:controller.signal})
        if(!controller.signal.aborted) setRuns(records)
      } catch { /* The full register retains its own refresh and error state. */ }
      finally {if(!controller.signal.aborted) timer=setTimeout(read,30000)}
    }
    timer=setTimeout(read,0)
    return ()=>{controller.abort();clearTimeout(timer)}
  },[])
  if(!runs.length) return null
  return <section className="landing-runs" aria-label="Recent UniteLabs runs"><div>
    <div className="runs-heading"><p className="overline">UniteLabs execution</p><Link className="text-link" href="/levels">Benchmark center ↗</Link></div>
    <div className="run-links">{runs.map(r=><Link key={r.id} href={"/levels/"+r.level+"/"+encodeURIComponent(r.id)}>
      <small>Level {r.level} · {r.status.replaceAll("_"," ")}</small><strong>{r.title}</strong>
      <span>{r.verified==="passed" ? "Result verified" : r.verified==="failed" ? "Verification failed" : "Result unverified"} · {r.id.slice(0,8)}</span>
    </Link>)}</div>
  </div></section>
}
