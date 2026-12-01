import type { Metadata } from "next"
import { type ReactNode } from "react"
import { WorkspaceNav } from "./workspace-nav"
import "./platform.css"
import "./studio/studio.css"

export const metadata: Metadata = {
  title: "Nightshift Labs",
  description: "Protocol preparation and scientific run evidence.",
}

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>
    <a className="skip" href="#content">Skip to content</a>
    <WorkspaceNav>{children}</WorkspaceNav>
  </body></html>
}
