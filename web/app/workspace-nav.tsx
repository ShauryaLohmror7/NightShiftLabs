"use client"
import Link from "next/link"
import { usePathname, useSearchParams } from "next/navigation"
import styles from "./workspace-nav.module.css"

const sections = [
  ["/studio", "Protocol"], ["/plan", "Plan"], ["/chaos", "ChaosLab"], ["/lab", "Workcell"],
  ["/schedule", "Schedule"], ["/operator", "Operator"], ["/reports", "Report"],
] as const

export function WorkspaceNav() {
  const path = usePathname()
  const search = useSearchParams()
  if (!sections.some(([url]) => url === path)) return null
  const context = new URLSearchParams()
  for (const key of ["experiment", "version", "run"]) {
    const value = search.get(key)
    if (value) context.set(key, value)
  }
  const suffix = context.size ? "?" + context.toString() : ""
  return <nav className={styles.nav} aria-label="Experiment workflow">{sections.map(([url, name]) =>
    <Link key={url} href={url + suffix} aria-current={path === url ? "page" : undefined}>{name}</Link>
  )}</nav>
}
