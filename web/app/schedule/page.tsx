import { ScheduleDesk } from "./schedule-desk"
import "./schedule.css"

export const metadata = { title: "Resource schedule · Nightshift Labs" }

export default async function SchedulePage({ searchParams }: {
  searchParams: Promise<{ experiment?: string | string[]; version?: string | string[] }>
}) {
  const { experiment = "", version = "" } = await searchParams
  return <section className="workspace schedule-desk">
    <h1>Resource schedule</h1>
    {typeof experiment === "string" && typeof version === "string"
      ? <ScheduleDesk key={JSON.stringify([experiment, version])} experiment={experiment} version={version} />
      : <p role="alert">Choose one experiment and one plan revision.</p>}
  </section>
}
