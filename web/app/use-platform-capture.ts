"use client"
import { useEffect, useState } from "react"
import { platformCapture, type PlatformCapture } from "../src/client/platform-capture"

export function usePlatformCapture(level:string,id:string) {
  const [record,setRecord] = useState<PlatformCapture>()
  const [error,setError] = useState("")
  useEffect(()=>{
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const value = await platformCapture(level,id,controller.signal)
        if (!controller.signal.aborted) {setRecord(value);setError("")}
      } catch(e) {if(!controller.signal.aborted) setError(e instanceof Error ? e.message : "Capture unavailable.")}
      finally {if(!controller.signal.aborted) timer=setTimeout(read,15000)}
    }
    void read()
    return ()=>{controller.abort();clearTimeout(timer)}
  },[level,id])
  return {record,error}
}
