import type { Metadata } from "next"
import MissionControl from "./monitor"
import { groups, stations } from "./geometry"
import styles from "./lab.module.css"

export const metadata: Metadata = { title: "Workcell · Nightshift Labs" }

export default async function Lab({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { run, capture, level, experiment } = await searchParams
  const invalid = [run, capture, level, experiment].some(v => v !== undefined && (typeof v !== "string" || !v.trim())) ||
    (run !== undefined && capture !== undefined) || (capture !== undefined && level === undefined)
  return <section className={styles.page}>
    <header className={styles.intro}>
      <h1>The workcell</h1>
      <p>Five instruments and a four-nest plate stand share one side of the PreciseFlex 400 rail.</p>
    </header>
    <MissionControl key={JSON.stringify([run, capture, level, experiment])} invalid={invalid}
      experiment={typeof experiment === "string" ? experiment : undefined}
      run={typeof run === "string" ? run : undefined} capture={typeof capture === "string" ? capture : undefined}
      level={typeof level === "string" ? level : undefined} />
    <section className={styles.register}>
      <header><h2>Station register</h2><p>Bench Y locates the nest along the bench. Rail gives the carriage coordinate for that nest.</p></header>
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
    </section>
  </section>
}
