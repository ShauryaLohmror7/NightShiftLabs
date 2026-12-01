"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { Intake } from "./intake"
import { ExperimentReview } from "./experiment-review"

export function StudioRoute() {
  const router = useRouter()
  const search = useSearchParams()
  const id = search.get("experiment")
  if (id && search.get("new") !== "1") return <ExperimentReview key={id} id={id} />
  return <Intake onCreated={(id, level) => {
    const query = new URLSearchParams({ experiment: id })
    if (level !== undefined) query.set("level", String(level))
    router.push("/studio?" + query)
  }} />
}
