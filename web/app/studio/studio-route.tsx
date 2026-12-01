"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { Intake } from "./intake"
import { ExperimentReview } from "./experiment-review"

export function StudioRoute() {
  const router = useRouter()
  const id = useSearchParams().get("experiment")
  if (id) return <ExperimentReview key={id} id={id} />
  return <Intake onCreated={id => router.push("/studio?" + new URLSearchParams({ experiment: id }))} />
}
