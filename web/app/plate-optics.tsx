"use client"

import {useEffect,useRef} from "react"

export function PlateOptics() {
  const surface=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const host=surface.current
    const source=host?.parentElement?.querySelector("img")
    if(!host || !source || !("ResizeObserver" in window))return
    const reduced=window.matchMedia("(prefers-reduced-motion: reduce)")
    let disposed=false
    let stop:(()=>void)|undefined
    void import("./optical-sweep").then(({startSweep})=>{
      if(!disposed)stop=startSweep(host,source,reduced)
    }).catch(()=>{ /* The responsive image remains available without the canvas. */ })
    return ()=>{disposed=true;stop?.()}
  },[])
  return <div ref={surface} className="pixel-surface" aria-hidden="true"/>
}
