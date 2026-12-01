"use client"
import {useEffect,useState} from "react"
import {request} from "../../src/client/transport"
import styles from "./receipts.module.css"

type Receipt={platform_run_id:string;status:string;start_time:string|null;end_time:string|null;team_name:string;device_set:string}
export function SmokeReceipts() {
  const [rows,setRows]=useState<Receipt[]>([])
  useEffect(()=>{
    const controller=new AbortController()
    request("/api/platform/smoke",value=>{
      if(!Array.isArray(value)||!value.every(r=>typeof r.platform_run_id==="string" && typeof r.status==="string")) throw Error("Invalid smoke receipt")
      return value as Receipt[]
    },{signal:controller.signal}).then(rows=>{if(!controller.signal.aborted)setRows(rows)}).catch(()=>{})
    return ()=>controller.abort()
  },[])
  if(!rows.length)return null
  return <section className={styles.receipts} aria-label="Platform connection check">
    <h2>Platform connection check</h2><p>The Hello World workflow verifies the team’s connection to the UniteLabs execution service.</p>
    <div className={styles.table}><table><thead><tr><th>Workcell</th><th>Platform run ID</th><th>Execution</th><th>Server start (UTC)</th><th>Server end (UTC)</th></tr></thead>
      <tbody>{rows.map(r=><tr key={r.platform_run_id}><th>{r.team_name} · {r.device_set}</th><td><code>{r.platform_run_id}</code></td>
        <td>{r.status}</td><td>{r.start_time??"Unknown"}</td><td>{r.end_time??"Unknown"}</td></tr>)}</tbody></table></div>
  </section>
}
