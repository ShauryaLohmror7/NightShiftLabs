import { Suspense } from "react"
import { StudioRoute } from "./studio-route"
import "./studio.css"

export default function StudioPage() {
  return <section className="workspace studio">
    <h1>Protocol studio</h1>
    <Suspense fallback={<p role="status">Opening studio…</p>}>
      <StudioRoute />
    </Suspense>
  </section>
}
