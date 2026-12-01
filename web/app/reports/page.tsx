import {MidnightEvidence} from "../midnight-evidence"
import { Report } from "./report"
import { RecordedReport } from "./capture"
import "./report.css"

export default async function ReportPage({ searchParams }: {
  searchParams: Promise<Record<string,string | string[] | undefined>>
}) {
  const {run: param,level,capture,demo,experiment,version} = await searchParams
  const run = (Array.isArray(param) ? param[0] : param)?.trim()
  return <article className="workspace science-report">
    <h1>Scientific report</h1>
    {demo!==undefined ? demo==="midnight-express" && typeof experiment==="string" && experiment && !param && !level && (capture===undefined || typeof capture==="string") && (version===undefined || typeof version==="string")
      ? <MidnightEvidence key={JSON.stringify([experiment,version,capture])} experiment={experiment} version={version} capture={capture} view="reports"/>
      : <p role="alert">Select a Midnight Express experiment to open its scientific report.</p> : typeof level==="string" && typeof capture==="string" ? <RecordedReport key={level+"/"+capture} level={level} id={capture}/> : <>
      <form action="/reports" method="get" className="report-lookup">
        <label htmlFor="report-run">Run ID</label>
        <input id="report-run" name="run" defaultValue={run} required key={run} autoComplete="off"/>
        <button>Open report</button>
      </form>
      <Report key={run || ""} run={run}/>
    </>}
  </article>
}
