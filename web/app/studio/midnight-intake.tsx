"use client"

import Link from "next/link"
import {useEffect,useRef,useState} from "react"
import {api} from "../../src/client/api"
import {errorMessage} from "./errors"

export function MidnightIntake({open}:{open:(id:string,level?:number)=>Promise<void>}){
  const [original,setOriginal]=useState("")
  const [text,setText]=useState("")
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  const [attempt,setAttempt]=useState(0)
  const key=useRef<{text:string;value:string}|null>(null)
  const lock=useRef(false)
  useEffect(()=>{
    let current=true
    api.midnightProtocol().then(row=>{
      if(current){setOriginal(row.protocol_text);setText(row.protocol_text);setError("")}
    }).catch(e=>{if(current)setError(errorMessage(e))})
    return ()=>{current=false}
  },[attempt])
  async function submit(){
    if(lock.current || !text.trim())return
    lock.current=true;setBusy(true);setError("")
    try{
      if(key.current?.text!==text)key.current={text,value:crypto.randomUUID()}
      const row=await api.createExperiment(text,"local_mock",key.current.value)
      await open(row.experiment_id)
    }catch(e){setError(errorMessage(e))}
    finally{lock.current=false;setBusy(false)}
  }
  return <section className="midnight-card">
    <small>Custom protocol · Reference plate QC</small><h2>Midnight Express</h2>
    <p>Mix one barcoded plate, read two reference wells, and let the measurements decide where the robot places it.</p>
    <dl><div><dt>Mix</dt><dd>3 s at 500 rpm</dd></div><div><dt>Read</dt><dd>A2 + H11 · 492 nm</dd></div><div><dt>Sort</dt><dd>0.005 OD per well</dd></div></dl>
    <details><summary>Read or edit protocol</summary><label htmlFor="midnight-text">Protocol text</label>
      <textarea id="midnight-text" value={text} disabled={busy || !original} onChange={e=>setText(e.target.value)} rows={13}/></details>
    <div className="studio-actions"><button disabled={busy || !original || !text.trim()} onClick={submit}>{busy ? "Preparing plan…" : "Submit and plan"}</button>
      <Link href="/studio?new=1">Choose another protocol</Link></div>
    {!original && !error && <p role="status">Loading protocol…</p>}
    {error && <p role="alert">{error} {!original && <button onClick={()=>setAttempt(n=>n+1)}>Retry</button>}</p>}
  </section>
}
