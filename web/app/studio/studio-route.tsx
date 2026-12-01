"use client"

import {useRouter,useSearchParams} from "next/navigation"
import {useState} from "react"
import {api} from "../../src/client/api"
import {Intake} from "./intake"
import {ExperimentReview} from "./experiment-review"
import {MidnightIntake} from "./midnight-intake"
import {errorMessage} from "./errors"

export function StudioRoute(){
  const router=useRouter()
  const search=useSearchParams()
  const id=search.get("experiment")
  const [pending,setPending]=useState(false)
  const [failure,setFailure]=useState<{id:string;error:string}>()
  async function open(id:string,level?:number){
    setPending(true)
    const query=new URLSearchParams({experiment:id})
    if(level!==undefined)query.set("level",String(level))
    try{
      const plan=(await api.versions(id)).at(-1) ?? await api.plan(id)
      if(plan.experiment_id!==id)throw Error("The returned plan belongs to a different experiment.")
      query.set("version",plan.plan_version)
      if(plan.evidence_ids?.some(ref=>ref.startsWith("protocol-sha256:")) && plan.actions.some(a=>a.action_id==="sort_accepted")){
        query.set("demo","midnight-express")
        router.push("/plan?"+query)
      }else router.push("/studio?"+query)
    }catch(e){
      setFailure({id,error:errorMessage(e)})
      router.push("/studio?"+query)
    }finally{setPending(false)}
  }
  if(id && search.get("new")!=="1")return <ExperimentReview key={id} id={id} planningError={failure?.id===id ? failure.error : undefined} onEdited={open}/>
  if(pending)return <p role="status">Extracting requirements and preparing your plan…</p>
  if(search.get("demo")==="midnight-express")return <MidnightIntake open={open}/>
  return <Intake onCreated={open}/>
}
