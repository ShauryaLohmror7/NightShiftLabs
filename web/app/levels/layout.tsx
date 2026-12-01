import type { ReactNode } from "react"
import { SmokeReceipts } from "./smoke-receipts"

export default function LevelLayout({children}:{children:ReactNode}) {
  return <>{children}<SmokeReceipts/></>
}
