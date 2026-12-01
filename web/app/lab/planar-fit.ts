import { stations } from "./geometry"

export type Axes = Partial<Record<"rail" | "column" | "shoulder" | "elbow" | "wrist" | "gripper", number | null>>
export type InventoryScope = { device: string; service: string; name: string; team: string; set: string; before: number; beforeUtc: string }
type Row = { s: number[]; y: number }
function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}
function angles(joints: Axes) {
  const {shoulder, elbow, wrist} = joints
  if (!(typeof shoulder === "number" && typeof elbow === "number" && typeof wrist === "number" &&
      [shoulder,elbow,wrist].every(Number.isFinite))) return []
  return [shoulder, shoulder + elbow, shoulder + elbow + wrist].map(a => a*Math.PI/180)
}

// The carriage-relative Y projection alone is constrained by the surveyed station coordinates.
export function planarPose(lengths: readonly number[], joints: Axes) {
  const a = angles(joints)
  if (a.length !== 3 || lengths.length !== 3 || lengths.some(v=>!Number.isFinite(v) || v<=0)) return []
  const points = [{x:0, y:0}]
  a.forEach((v,i) => points.push({x:points[i].x+lengths[i]*Math.cos(v), y:points[i].y+lengths[i]*Math.sin(v)}))
  return points
}

// Three-column least squares with column orthogonalization; reject weakly identified lengths.
function solve(rows: Row[]) {
  const q: number[][] = [], r = Array.from({length:3}, () => [0,0,0])
  const dot = (a:number[],b:number[]) => a.reduce((sum,v,i)=>sum+v*b[i],0)
  for (let j=0;j<3;j++) {
    const v = rows.map(row=>row.s[j])
    for (let i=0;i<j;i++) {
      r[i][j] = dot(q[i],v)
      v.forEach((_,k)=>{ v[k]-=r[i][j]*q[i][k] })
    }
    r[j][j] = Math.hypot(...v)
    if (r[j][j]<0.01) return
    q.push(v.map(x=>x/r[j][j]))
  }
  const fitted = q.map(col=>dot(col,rows.map(row=>row.y)))
  for (let i=2;i>=0;i--) {
    for(let j=i+1;j<3;j++) fitted[i]-=r[i][j]*fitted[j]
    fitted[i]/=r[i][i]
  }
  const reach = fitted.reduce((a,b)=>a+b,0)
  // Sanity bounds for the documented extended-reach 750 mm model, not metrological tolerances.
  return fitted.every(x=>x>0 && x<750) && reach>=675 && reach<=825 ? fitted : undefined
}

export function fitInventory(doc:unknown, scope?:InventoryScope) {
  if (!record(doc) || doc.source!=="platform" || doc.kind!=="pf400.teach_points" || !Array.isArray(doc.points) ||
      !record(doc.device) || typeof doc.device_set!=="string" || !/^sim-(?:[1-9]|10)$/.test(doc.device_set) ||
      doc.device.display_name !== "PF400 750 mm, extended reach, on rail - Sim "+doc.device_set.slice(4) ||
      typeof doc.device.id!=="string" || typeof doc.device.service_id!=="string" || typeof doc.team_name!=="string" ||
      typeof doc.snapshot_sha256!=="string" || !/^[a-f0-9]{64}$/.test(doc.snapshot_sha256) ||
      typeof doc.observed_at!=="string" || !/(?:Z|\+00:00)$/.test(doc.observed_at)) return
  const observed = Date.parse(doc.observed_at) + Number("0." + (/\.(\d{3})(\d+)/.exec(doc.observed_at)?.[2] ?? "0"))
  if (!Number.isFinite(observed) || scope && (doc.device.id!==scope.device || doc.device.service_id!==scope.service ||
      doc.device.display_name!==scope.name || doc.team_name!==scope.team || doc.device_set!==scope.set ||
      !Number.isFinite(scope.before) || observed>scope.before)) return
  const rows: Row[]=[]
  for(const station of stations) {
    const points=doc.points.filter(p=>record(p) && p.kind==="NEST" && p.station===station.id)
    if(points.length!==1 || !record(points[0].joints)) return
    const j=points[0].joints, a=angles(j)
    if(a.length!==3 || typeof j.rail!=="number" || !Number.isFinite(j.rail) || Math.abs(j.rail)>500) return
    rows.push({s:a.map(Math.sin),y:station.benchY-j.rail})
  }
  const lengths=solve(rows)
  if (!lengths) return
  let worst=0
  for(let i=0;i<rows.length;i++) {
    const held=solve(rows.filter((_,k)=>k!==i))
    if(!held) return
    worst=Math.max(worst,Math.abs(rows[i].s.reduce((sum,v,k)=>sum+v*held[k],0)-rows[i].y))
  }
  if(worst>1) return
  return {lengths, worst, count:rows.length, observedAt:doc.observed_at, digest:doc.snapshot_sha256}
}
