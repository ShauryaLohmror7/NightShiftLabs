import { carriageAnchor, stationAnchor } from "./geometry"
import type { JointSample } from "./joint-reading"
import type { Frame } from "./projection"
import styles from "./lab.module.css"

export function ObservationPanel({ frame, measured }: { frame: Frame; measured?: JointSample }) {
  const robot = frame.robot
  const fields = (frame.resources ?? []).filter(field => field.key !== "robot.gripper")
  return <section className={styles.log}><h3>Workcell observations</h3>
    <p>Observation feed · <b>{frame.connection}</b></p>
    <dl className={styles.readings}>
      <dt>PF400 carriage</dt><dd>{measured ? measured.axes.rail + " mm · measured rail" : robot.location ?? robot.status}
        {!measured && robot.location && !carriageAnchor(robot.location) && " · outside schematic"}</dd>
      <dt>Gripper</dt><dd>{measured ? measured.axes.gripper + " mm · measured width" : frame.gripper?.status === "observed" ? String(frame.gripper.value) : frame.gripper?.status ?? "unknown"}</dd>
      {frame.plates.length ? frame.plates.map(plate => <div key={plate.id}>
        <dt>{plate.id}</dt><dd>{plate.location ?? plate.status}{plate.location && !stationAnchor(plate.location) && " · outside schematic"}</dd>
      </div>) : <><dt>Plates</dt><dd>Locations unknown</dd></>}
      {fields.length ? fields.map(field => <div key={field.key}>
        <dt>{field.key}</dt><dd>{field.status === "observed" ? String(field.value) : field.status}</dd>
      </div>) : <><dt>Instruments</dt><dd>States unknown</dd></>}
    </dl>
    {frame.operations?.map(op => <p key={op.startEventId}>
      <b>SDK operation in progress</b> · {op.deviceId} · {op.operation}
    </p>)}
    {frame.activities?.map(activity => <p key={activity.startEventId}>
      <b>Reserved transfer</b> · {activity.plateId} · {activity.from && activity.to ? activity.from + " → " + activity.to : "route unreported"} · {activity.mover}
    </p>)}
    {Boolean(frame.transfers?.length) && <details open><summary>Recent observed transfers</summary><ul>
      {frame.transfers?.slice(-4).reverse().map(t => <li key={JSON.stringify([t.plateId,t.to.eventId])}>
        {t.plateId} · {t.from.location} → {t.to.location} <small>#{t.from.sequence} → #{t.to.sequence}</small>
      </li>)}
    </ul></details>}
    {frame.placementReceipts?.filter(receipt => receipt.evidence.sequence === frame.sequence).map(receipt =>
      <p key={receipt.evidence.eventId}><b>Placement receipt</b> · {receipt.plateId} · {receipt.from} → {receipt.to}
        {receipt.mover && " · " + receipt.mover}</p>)}
    {frame.snapshot && <details><summary>Observation evidence · #{frame.snapshot.sequence}</summary>
      <time>{new Date(frame.snapshot.atMs).toISOString()}</time><p>{frame.snapshot.evidenceIds.join(" · ")}</p>
      <ul>{frame.plates.map(plate => plate.lastObserved && <li key={plate.id}>
        {plate.id} · last observed {plate.lastObserved.location} · event #{plate.lastObserved.sequence} · <time>{new Date(plate.lastObserved.atMs).toISOString()}</time>
      </li>)}</ul></details>}
  </section>
}
