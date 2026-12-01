"use client"

import { useEffect, useRef } from "react"

// Leave the server-rendered photograph in place throughout enhancement and teardown.
export function PlateOptics() {
  const surface = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const host = surface.current
    if (!host || !("IntersectionObserver" in window)) return
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)")
    let visible = false
    let disposed = false
    let cleanup: (() => void) | undefined
    let generation = 0

    function sync() {
      const current = ++generation
      cleanup?.()
      cleanup = undefined
      if (!host || disposed || !visible || document.hidden || preference.matches) return
      void import("./optical-sweep").then(({ startSweep }) => {
        if (generation === current && !disposed) cleanup = startSweep(host)
      }).catch(() => { /* The photograph also serves clients without the shader chunk. */ })
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      sync()
    })
    observer.observe(host)
    preference.addEventListener("change", sync)
    document.addEventListener("visibilitychange", sync)
    return () => {
      disposed = true
      cleanup?.()
      observer.disconnect()
      preference.removeEventListener("change", sync)
      document.removeEventListener("visibilitychange", sync)
    }
  }, [])
  return <div ref={surface} className="optics-surface" aria-hidden="true" />
}
