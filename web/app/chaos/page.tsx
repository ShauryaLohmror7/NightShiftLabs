import { Suspense } from "react"
import { ChaosLab } from "./workspace"

export default function ChaosPage() {
  return <Suspense fallback={<p role="status">Loading ChaosLab…</p>}><ChaosLab /></Suspense>
}
