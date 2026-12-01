"use client"

import { useEffect, useState } from "react"
import { api } from "../../src/client/api"
import type { ExecutionEvent, ExperimentResult, ExperimentSpec, WorkflowPlan } from "../../src/client/contracts.generated"

type TraceData = { spec?: ExperimentSpec; plan?: WorkflowPlan; events: Record<string, ExecutionEvent>; stream: string; notices: string[] }

export function TraceView({ report, data }: { report: ExperimentResult; data: TraceData }) {
  const { spec, plan, events, notices } = data
  const refs = new Map(Object.entries(report.evidence_by_requirement))
  const ids = [...new Set([...(spec?.requirements.map(r => r.requirement_id) ?? []), ...refs.keys()])]
  const evidence = [...new Set([...refs.values()].flat())]
  const missingKeys = spec?.output_keys.filter(key => !Object.hasOwn(report.result, key))
  return <section><h2>Requirement trace</h2>
    {notices.map(message => <p role="status" key={message}>{message}</p>)}
    {missingKeys && missingKeys.length > 0 && <p className="report-warning">Missing required outputs · {missingKeys.join(", ")}</p>}
    {ids.length ? <div className="report-scroll"><table><caption>Protocol requirements and supporting records</caption>
      <thead><tr>{["Requirement", "Planned actions", "Evidence"].map(t => <th scope="col" key={t}>{t}</th>)}</tr></thead>
      <tbody>{ids.map(id => {
        const requirement = spec?.requirements.find(r => r.requirement_id === id)
        const actions = plan?.actions.filter(a => a.requirement_ids.includes(id))
        const links = [...new Set(refs.get(id))]
        return <tr key={id}><th scope="row"><code>{id}</code><br/>{requirement?.source.quote || "Source text unavailable"}</th>
          <td>{actions?.length ? actions.map(a => <div key={a.action_id}><code>{a.action_id}</code> · {a.operation}</div>) : "No action supplied"}</td>
          <td>{links.length ? links.map(ref => <div key={ref}><a href={"#report-evidence-" + evidence.indexOf(ref)}>{ref}</a></div>) : "Missing evidence"}</td></tr>
      })}</tbody></table></div> : <p>No requirement links available.</p>}
    {evidence.length > 0 && <><h3>Evidence records</h3><p role="status">Evidence source · {data.stream}</p>
      {evidence.map((id, i) => {
        const event = Object.hasOwn(events, id) ? events[id] : undefined
        return <article className="report-record" id={"report-evidence-" + i} key={id} tabIndex={-1}>
          <h4>{id}</h4>
          {event ? <><p>{event.kind} · {event.source} · Sequence {event.sequence} · <time>{event.timestamp}</time></p>
            <p>Action {event.action_id ?? "unavailable"}{event.device_id && " · Device " + event.device_id}{event.plate_id && " · Plate " + event.plate_id}</p>
            <details><summary>Event payload</summary><pre>{JSON.stringify(event.payload, null, 2)}</pre></details></>
            : <p>Referenced record unavailable.</p>}
        </article>
      })}</>}
  </section>
}

export function Trace({ report, fixture }: { report: ExperimentResult; fixture: boolean }) {
  const [data, setData] = useState<TraceData>({ events: {}, stream: "Loading", notices: [] })
  useEffect(() => {
    let active = true
    let close: (() => void) | undefined
    const update = (patch: Partial<TraceData>) => { if (active) setData(d => ({ ...d, ...patch })) }
    const notice = (message: string) => { if (active) setData(d => ({ ...d, notices: [...d.notices, message] })) }
    const wanted = new Set(Object.values(report.evidence_by_requirement).flat())
    const receive = (event: ExecutionEvent) => {
      if (active && wanted.has(event.event_id) && event.run_id === report.run_id &&
          event.plan_version === report.plan_version && event.source === report.source) {
        wanted.delete(event.event_id)
        setData(d => ({ ...d, events: { ...d.events, [event.event_id]: event } }))
        if (!fixture && !wanted.size) {
          queueMicrotask(() => { close?.(); update({ stream: "All cited records loaded" }) })
        }
      }
    }
    const source = fixture ? api.fixture("ExperimentSpec") : api.experiment(report.experiment_id).then(x => x.spec)
    void source.then(spec => {
      if (spec?.experiment_id === report.experiment_id) update({ spec })
      else notice("Protocol source unavailable.")
    }).catch(() => notice("Protocol source unavailable."))
    const versions = fixture ? api.fixture("WorkflowPlan").then(p => [p]) : api.versions(report.experiment_id)
    void versions.then(plans => {
      const plan = plans.find(p => p.experiment_id === report.experiment_id && p.plan_version === report.plan_version)
      if (plan) update({ plan })
      else notice("The recorded plan version is unavailable.")
    }).catch(() => notice("The recorded plan version is unavailable."))
    if (wanted.size) {
      if (fixture) {
        void api.fixture("ExecutionEvent").then(event => { receive(event); update({ stream: "Contract fixture" }) })
          .catch(() => update({ stream: "Fixture unavailable" }))
      } else {
        close = api.events(report.run_id, 0, receive, stream => update({ stream }))
      }
    }
    return () => { active = false; close?.() }
  }, [fixture, report])
  return <TraceView report={report} data={data}/>
}
