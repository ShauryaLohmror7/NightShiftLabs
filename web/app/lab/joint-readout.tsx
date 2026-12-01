import {MeasuredPlanarChain} from "./planar-chain"
import { jointAxes, type JointCursor } from "./joint-reading"
import styles from "./lab.module.css"

export function JointReadout({ cursor, device, unavailable, waiting, error, count }: {
  cursor: JointCursor; device?: string; unavailable?: boolean; waiting?: boolean; error?: boolean; count: number
}) {
  const { sample, current } = cursor
  return <section className={styles.joints} aria-label="Measured PF400 joint positions">
    <header><div><small>Connector observations</small><h3>PF400 joint positions</h3></div>
      <span>{error ? "Feed unavailable" : current ? "Measured" : sample ? "Last sample · stale" :
        waiting ? "Checking" : unavailable ? "No recorded telemetry" : "No sample at this time"}</span></header>
    {sample ? <>
      <p>{device} · Observer receipt <time dateTime={sample.utc}>{sample.utc}</time> · sample <code>{sample.session}/{sample.sequence}</code></p>
      <dl>{jointAxes.map(([axis, label, unit]) => <div key={axis}><dt>{label}</dt>
        <dd>{unit === "°" && <span aria-hidden="true" className={styles.angleGlyph}
          style={{ transform: "rotate(" + sample.axes[axis] + "deg)" }}/>}
          {sample.axes[axis]} <small>{unit}</small></dd></div>)}</dl>
      <MeasuredPlanarChain sample={sample} stale={!current}/>
    </> : count > 0 && <p>{count} samples in this recording.</p>}
  </section>
}
