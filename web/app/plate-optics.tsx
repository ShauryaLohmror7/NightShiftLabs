"use client"
import { useEffect, useRef } from "react"

// A static 96-well diagram remains visible when rendering or motion is unavailable.
export function PlateOptics() {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const media = matchMedia("(prefers-reduced-motion: reduce)")
    function update() {
      const offset = media.matches ? 0 : Math.min(window.scrollY / 18, 12)
      node?.style.setProperty("--tilt", `${offset}deg`)
    }
    update()
    window.addEventListener("scroll", update, { passive: true })
    media.addEventListener("change", update)
    return () => { window.removeEventListener("scroll", update); media.removeEventListener("change", update) }
  }, [])
  return <div ref={ref} className="plate-stage" aria-hidden="true"><div className="plate">
    {Array.from({ length: 96 }, (_, i) => <i key={i}/>)}
  </div></div>
}
