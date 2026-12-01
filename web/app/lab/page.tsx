import type { Metadata } from "next"
import {MidnightEvidence} from "../midnight-evidence"
import { TeachPoints } from "./teach-points"
import { LatestRecording } from "./latest"
import MissionControl from "./monitor"
import { groups, stations } from "./geometry"
import styles from "./lab.module.css"

export const metadata: Metadata = { title: "Mission Control · Nightshift Labs" }

export default async function Lab({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { run, capture, level, experiment, demo, version } = await searchParams
  const invalid = [run, capture, level, experiment].some(v => v !== undefined && (typeof v !== "string" || !v.trim())) ||
    (run !== undefined && capture !== undefined) || (capture !== undefined && level === undefined)
  return <section className={styles.page}>
    <header className={styles.intro}>
      <div><p className={styles.eyebrow}>Execution workspace</p><h1>Mission Control</h1></div>
      {!demo && !experiment && !run && !capture && !level && !invalid ? <LatestRecording/> :
        <p className={styles.topology}>6 station groups <span> / </span> PreciseFlex 400 rail</p>}
    </header>
    {demo !== undefined ? demo==="midnight-express" && typeof experiment==="string" && experiment && !run && !level && (capture===undefined || typeof capture==="string") && (version===undefined || typeof version==="string")
      ? <MidnightEvidence key={JSON.stringify([experiment,version,capture])} experiment={experiment} version={version} capture={capture} view="lab"/>
      : <p role="alert">Select a Midnight Express experiment to open its workcell.</p> : <MissionControl key={JSON.stringify([run, capture, level, experiment])} invalid={invalid}
      experiment={typeof experiment === "string" ? experiment : undefined}
      run={typeof run === "string" ? run : undefined} capture={typeof capture === "string" ? capture : undefined}
      level={typeof level === "string" ? level : undefined} />}
    <TeachPoints/>
    <details className={styles.register}>
      <summary>Station coordinates <small>9 nests</small></summary><p>Bench Y locates the nest along the bench. Rail gives the carriage coordinate for that nest.</p>
      <div className={styles.tableWrap} role="region" aria-label="Station coordinates" tabIndex={0}>
        <table>
          <caption>Documented nest coordinates, from the Hettich to the incubator</caption>
          <thead><tr><th scope="col">Nest</th><th scope="col">Station</th><th scope="col">Bench Y (mm)</th><th scope="col">Rail (mm)</th></tr></thead>
          <tbody>{stations.map(station => <tr key={station.id}>
            <th scope="row">{station.id}</th>
            <td>{groups[station.group].name}<span>{station.site}</span></td>
            <td>{station.benchY}</td><td>{station.rail}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </section>
}
