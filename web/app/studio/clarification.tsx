"use client"

import {useEffect,useRef,useState} from "react"
import {api,type Mode} from "../../src/client/api"
import {errorMessage} from "./errors"

type Field={id:string;label:string;kind:"output"|"procedure"|"replace"|"detail";quote?:string;start?:number;end?:number}
function questions(text:string,ambiguities:readonly string[]):Field[]{
  const fields:Field[]=[]
  for(const [i,q] of ambiguities.entries()){
    const match=q.match(/“(.+?)” at offset (\d+)/)
    if(match){
      const offset=Number(match[2])
      const start=Array.from(text).slice(0,offset).join("").length, quote=match[1], end=start+quote.length
      if(text.slice(start,end)===quote){
        if(fields.some(f=>f.start!==undefined && f.end!==undefined && f.start<=start && f.end>=end))continue
        fields.push({id:"quantity-"+start,label:"What quantity and unit should replace this?",kind:"replace",quote,start,end});continue
      }
    }
    const kind=q.includes("top-level keys") ? "output" : q.includes("actions and measurements") ? "procedure" : "detail"
    fields.push({id:"question-"+i,kind,label:kind==="output" ? "What should the report return?" : kind==="procedure" ? "Which actions and measurements should the lab perform?" : q.replace(/ at offset \d+/g,"")})
  }
  return fields
}
type Answers=Record<string,string>
type Draft={answers:Answers;manual:boolean;text:string}
export function Clarification({id,source,mode,ambiguities,onEdited}:{id:string;source:string;mode:Mode;ambiguities:string[];onEdited:(id:string)=>Promise<void>}){
  const key="nightshift.clarify."+id
  const fields=questions(source,ambiguities)
  const [draft,setDraft]=useState<Draft>(()=>{
    try{const x=JSON.parse(sessionStorage.getItem(key) ?? "null")
      if(x && typeof x.text==="string" && typeof x.manual==="boolean" && x.answers && Object.values(x.answers).every(v=>typeof v==="string"))return x
    }catch{}
    return {answers:{},manual:!fields.length,text:source}
  })
  const {manual,text,answers}=draft
  const [busy,setBusy]=useState(false),[error,setError]=useState("")
  const submitKey=useRef<{text:string;key:string}|null>(null)
  const editor=useRef<HTMLTextAreaElement>(null)
  const heading=useRef<HTMLHeadingElement>(null)
  useEffect(()=>{heading.current?.focus({preventScroll:true})},[])
  useEffect(()=>{try{sessionStorage.setItem(key,JSON.stringify(draft))}catch{}},[draft,key])
  function compiled(){
    if(manual)return text
    let result=source
    for(const f of fields.filter(f=>f.kind==="replace").sort((a,b)=>b.start!-a.start!)){
      if(answers[f.id]?.trim())result=result.slice(0,f.start)+answers[f.id].trim()+result.slice(f.end)
    }
    for(const f of fields.filter(f=>f.kind!=="replace")){
      const answer=answers[f.id]?.trim()
      if(answer)result+="\n\n"+(f.kind==="output" ? "RESULT keys: " : "")+answer
    }
    return result
  }
  async function submit(){
    const revised=compiled()
    if(busy || revised===source || !revised.trim())return
    setBusy(true);setError("")
    try{
      if(submitKey.current?.text!==revised)submitKey.current={text:revised,key:crypto.randomUUID()}
      const result=await api.editProtocol(id,revised,mode,submitKey.current.key)
      await onEdited(result.experiment_id)
    }catch(e){setError(errorMessage(e))}finally{setBusy(false)}
  }
  return <form className="midnight-card clarify" onSubmit={e=>{e.preventDefault();void submit()}}>
    <h2 tabIndex={-1} ref={heading}>{fields.length ? "A few details before planning" : "Edit your protocol"}</h2>
    <p>{manual ? "Edit the submitted text below, then check it again." : "Fill in the missing details. Your submitted protocol is saved below."}</p>
    <fieldset disabled={busy}>{manual ? <label>Protocol text<textarea ref={editor} value={text} onChange={e=>setDraft({...draft,text:e.target.value})}/></label>
      : fields.map(f=><label key={f.id}>{f.label}{f.quote && <q>{f.quote}</q>}
        <input required value={answers[f.id] ?? ""} placeholder={f.kind==="output" ? "Output field names, separated by commas" : undefined}
          onChange={e=>setDraft({...draft,answers:{...answers,[f.id]:e.target.value}})}/>
        {f.kind==="output" && /return growth rates/i.test(source) && !answers[f.id] &&
          <button type="button" className="studio-secondary" onClick={()=>setDraft({...draft,answers:{...answers,[f.id]:"growth_rates"}})}>Use growth_rates</button>}
      </label>)}</fieldset>
    {!manual && <details><summary>Submitted protocol</summary><pre>{source}</pre></details>}
    <div className="studio-actions"><button disabled={busy || compiled()===source}>{busy ? "Checking…" : "Check edits and plan"}</button>
      {!manual && <button className="studio-secondary" type="button" onClick={()=>{
        const current=compiled(),quote=fields.find(f=>f.quote)?.quote
        setDraft({...draft,manual:true,text:current})
        requestAnimationFrame(()=>{editor.current?.focus();const at=quote ? current.indexOf(quote) : -1;if(at>=0)editor.current?.setSelectionRange(at,at+quote!.length)})
      }}>Edit full protocol</button>}</div>{error && <p role="alert">{error}</p>}
  </form>
}
