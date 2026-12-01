import type { Metadata } from "next"
import Diagram from "./diagram"
import { groups, stations } from "./geometry"
import Viewer from "./viewer"
import styles from "./lab.module.css"

export const metadata: Metadata = { title: "Workcell · Nightshift Labs" }

export default async function Lab({ searchParams }: { searchParams: Promise<{ run?: string | string[] }> }) {
  const { run } = await searchParams
  return <section className={styles.page}>
    <header className={styles.intro}>
      <h1>The workcell</h1>
      <p>Five instruments and a four-nest plate stand share one side of the PreciseFlex 400 rail.</p>
    </header>
    {run && <p className={styles.notice}>Station reference only. Plate and arm positions for this run are unavailable.</p>}
    <Viewer diagram={<Diagram />} />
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
