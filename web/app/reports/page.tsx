import { Report } from "./report"
import { RecordedReport } from "./capture"
import "./report.css"

export default async function ReportPage({ searchParams }: {
  searchParams: Promise<{ run?: string | string[]; level?: string; capture?: string }>
}) {
  const {run: param,level,capture} = await searchParams
  const run = (Array.isArray(param) ? param[0] : param)?.trim()
  return <article className="workspace science-report">
    <h1>Scientific report</h1>
    {level && capture ? <RecordedReport key={level+"/"+capture} level={level} id={capture}/> : <>
      <form action="/reports" method="get" className="report-lookup">
        <label htmlFor="report-run">Run ID</label>
        <input id="report-run" name="run" defaultValue={run} required key={run} autoComplete="off"/>
        <button>Open report</button>
      </form>
      <Report key={run || ""} run={run}/>
    </>}
  </article>
}
