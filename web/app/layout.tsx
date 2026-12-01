import type { Metadata } from "next"
import Link from "next/link"
import { type ReactNode } from "react"
import { WorkspaceNav } from "./workspace-nav"
import "./platform.css"

export const metadata: Metadata = {
  title: "Nightshift Labs",
  description: "Protocol preparation and scientific run evidence.",
}

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>
    <a className="skip" href="#content">Skip to content</a>
    <header className="mast"><Link className="brand" href="/">Nightshift <span>Labs</span></Link>
      <nav aria-label="Workspace"><Link href="/levels">Benchmark center</Link><Link href="/studio">Protocol studio</Link><Link href="/lab">Workcell</Link><Link href="/demo">Evidence</Link></nav>
    </header>
    <WorkspaceNav>{children}</WorkspaceNav>
  </body></html>
}
