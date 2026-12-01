"use client"

import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import { ControllerRecording } from "./lab/controller-recording"
import { ControllerLaunch } from "./lab/controller-launch"
import { api, type ApprovedPackage } from "../src/client/api"
import { request } from "../src/client/transport"
import dynamic from "next/dynamic"
import { practices, type PracticeEntry } from "../src/client/practice"
import { CaptureWorkspace } from "./capture-workspace"
import { ExperimentActivity } from "./workspace-activity"
import styles from "./workspace-nav.module.css"
import { WorkbenchHeader } from "./workbench-header"

const PracticeWorkspace = dynamic(() => import("./practice-workspace").then(module => module.PracticeWorkspace))

const sections = [
  ["/studio", "Protocol Studio"], ["/plan", "Planner"], ["/chaos", "ChaosLab"], ["/schedule", "Optimizer"],
  ["/lab", "Mission Control"], ["/operator", "Operator Console"], ["/reports", "Results"],
] as const
const storageKey = "nightshift.active-experiment.v1"
const subscribe = () => () => {}
const serverSnapshot = () => false
const clientSnapshot = () => true
type Experiment = Awaited<ReturnType<typeof api.experiments>>[number]
type Run = Awaited<ReturnType<typeof api.runs>>[number]

export function WorkspaceNav({ children }: { children: ReactNode }) {
  const path = usePathname()
  if (!sections.some(([url]) => url === path)) return <><WorkbenchHeader path={path}/><main id="content">{children}</main></>
  return <Suspense fallback={<><WorkbenchHeader path={path}/><main id="content" data-workspace={path} className="workspace">Opening workspace…</main></>}>
    <Workspace path={path}>{children}</Workspace>
  </Suspense>
}

function selection(input: URLSearchParams) {
  const query = new URLSearchParams()
  const practice = input.get("practice")
  if (practice) return new URLSearchParams({practice})
  const capture = input.get("capture")
  if (capture && input.get("level")) {
    query.set("level", input.get("level")!)
    query.set("capture", capture)
  } else {
    if(input.get("demo")==="midnight-express"){
      query.set("demo","midnight-express")
      if(capture)query.set("capture",capture)
    }
    for (const key of ["experiment", "version", "run"]) {
      const value = input.get(key)
      if (value) query.set(key, value)
    }
  }
  return query
}
function href(path: string, context: URLSearchParams) {
  return context.size ? path + "?" + context : path
}
function savedSelection() {
  try { return selection(new URLSearchParams(sessionStorage.getItem(storageKey) ?? "")) }
  catch { return new URLSearchParams() }
}

function Workspace({ path, children }: { path: string; children: ReactNode }) {
  const router = useRouter()
  const search = useSearchParams()
  const mounted = useSyncExternalStore(subscribe, clientSnapshot, serverSnapshot)
  const explicitNew = search.has("new") || search.get("fixture") === "1"
  const explicit = selection(new URLSearchParams(search.toString()))
  const restoring = mounted && !explicitNew && !explicit.size
  const context = restoring ? savedSelection() : explicit
  const serialized = context.toString()
  const restoringSaved = restoring && !!serialized
  const exp = context.get("experiment") ?? ""
  const run = context.get("run") ?? ""
  const version = context.get("version") ?? ""
  const customDemo=context.get("demo")==="midnight-express"
  const practice = context.get("practice")
  const [recordings,setRecordings] = useState<PracticeEntry[]>([])
  const capture = customDemo ? null : context.get("capture")
  const level = context.get("level")
  const [captures,setCaptures] = useState<{id:string;level:number;title:string;status:string}[]>([])
  const [official,setOfficial]=useState<{id:string;level:number|null}>()
  const [packages,setPackages] = useState<ApprovedPackage[]>([])
  const [inventory, setInventory] = useState<Experiment[]>([])
  const [runs, setRuns] = useState<{id: string; items: Run[]}>({id:"",items:[]})
  const [lookup, setLookup] = useState<{id:string; value: Awaited<ReturnType<typeof api.runContext>> | null; error?: string}>()
  const [refresh, setRefresh] = useState(0)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const execution = useRef<{scope:string;key:string} | null>(null)
  const active = inventory.find(item => item.experiment_id === exp)
  const selectedRun = lookup?.id === run ? lookup : undefined
  const runMismatch = selectedRun?.value && ((exp && selectedRun.value.experiment_id !== exp) ||
    (version && selectedRun.value.plan_version !== version))

  useEffect(() => {
    if (!mounted) return
    if (restoringSaved) {
      const restored = new URLSearchParams(search.toString())
      for (const [k,v] of new URLSearchParams(serialized)) restored.set(k,v)
      router.replace(href(path, restored), {scroll:false})
    } else {
      try {
        if (explicitNew) sessionStorage.removeItem(storageKey)
        else if (serialized) sessionStorage.setItem(storageKey, serialized)
      } catch { /* URL stays usable when per-tab storage is unavailable. */ }
    }
  }, [explicitNew, mounted, path, restoringSaved, router, search, serialized])

  useEffect(() => {
    let current = true
    const approved = () => api.platformPackages().then(items => { if (current) setPackages(items) })
      .catch(() => { if (current) setPackages([]) })
    void approved()
    window.addEventListener("focus", approved)
    const load = () => api.experiments().then(items => { if (current) setInventory(items) })
      .catch(() => { /* Keep explicit experiment links available offline. */ })
    void load()
    window.addEventListener("focus", load)
    return () => { current = false; window.removeEventListener("focus", load); window.removeEventListener("focus", approved) }
  }, [exp, refresh])
  useEffect(() => {
    let current = true
    if (exp) api.runs(exp).then(items => { if (current) setRuns({id:exp,items}) })
      .catch(() => { if (current) setRuns({id:exp,items:[]}) })
    return () => { current = false }
  }, [exp, refresh, run, path])
  useEffect(() => {
    let current = true
    if (run) api.runContext(run).then(value => {
      if (!current) return
      setLookup({id:run,value})
      if ((!exp || !version) && (!exp || exp === value.experiment_id) && (!version || version === value.plan_version)) {
        const updated = new URLSearchParams(search.toString())
        updated.set("experiment", value.experiment_id)
        updated.set("version", value.plan_version)
        router.replace(href(path, updated), {scroll:false})
      }
    }).catch(e => { if (current) setLookup({id:run,value:null,error:e.message}) })
    return () => { current = false }
  }, [exp, path, refresh, router, run, search, version])

  useEffect(() => {
    const controller = new AbortController()
    practices(controller.signal).then(items=>{if(!controller.signal.aborted)setRecordings(items)}).catch(()=>{})
    async function refreshCaptures() {
      try {
        const options = await request("/api/levels", value=>{
          if (!value || typeof value !== "object" || !("levels" in value) || !Array.isArray(value.levels)) throw Error("Register unavailable")
          return value.levels.flatMap(row=>Array.isArray(row.captures) ? row.captures.filter((c:{source?:string})=>c.source==="platform")
            .map((c:{platform_run_id:string;status:string})=>({id:c.platform_run_id,level:row.level as number,title:row.title as string,status:c.status})) : [])
        },{signal:controller.signal})
        if(!controller.signal.aborted) setCaptures(options)
      } catch { /* The local experiment list remains independently available. */ }
    }
    void refreshCaptures()
    window.addEventListener("focus",refreshCaptures)
    return ()=>{controller.abort();window.removeEventListener("focus",refreshCaptures)}
  },[refresh])
  useEffect(()=>{
    const controller=new AbortController()
    if(exp) request("/api/experiments/"+encodeURIComponent(exp)+"/official-level",v=>{
      if(!v || typeof v!=="object" || !("experiment_id" in v) || v.experiment_id!==exp ||
        !("level" in v) || !(v.level===null || typeof v.level==="number")) throw Error("Protocol lookup unavailable")
      return v.level
    },{signal:controller.signal}).then(level=>{if(!controller.signal.aborted)setOfficial({id:exp,level})}).catch(()=>{})
    return ()=>controller.abort()
  },[exp])
  const linkedCapture=official?.id===exp ? captures.find(c=>c.level===official.level) : undefined
  function chooseExperiment(id: string) {
    setError("")
    const recording = recordings.find(p => "practice/"+p.practice_run_id === id)
    if (recording) { router.push(href(path,new URLSearchParams({practice:recording.practice_run_id}))); return }
    const pkg = packages.find(p => "approved/"+p.revision+"/"+p.experiment_id+"/"+p.plan_version===id)
    if (pkg) {
      router.push(href(path,new URLSearchParams({experiment:pkg.experiment_id,version:pkg.plan_version})))
      return
    }
    const platform = captures.find(c=>"capture/"+c.level+"/"+c.id===id)
    if(platform){
      router.push(href(path,new URLSearchParams({level:String(platform.level),capture:platform.id})))
      return
    }
    router.push(id ? href(path, new URLSearchParams({experiment:id})) : "/studio?new=1")
  }
  function chooseRun(id: string) {
    const next = new URLSearchParams({experiment:exp})
    const item = runs.items.find(r => r.run_id === id)
    if (item) { next.set("run", id); next.set("version", item.plan_version) }
    setError("")
    router.push(href(path,next))
  }
  async function startLocal() {
    if (busy || active?.mode !== "local_mock") return
    setBusy(true); setError("")
    try {
      const pin = version || (await api.versions(exp)).at(-1)?.plan_version
      if (!pin) throw Error("Create a plan in Protocol Studio first.")
      const scope = exp + "/" + pin
      if (execution.current?.scope !== scope) execution.current = {scope,key:crypto.randomUUID()}
      const result = await api.execute(exp,pin,execution.current.key)
      execution.current = null
      if (selection(new URLSearchParams(location.search)).toString() !== serialized) return
      setRefresh(v => v + 1)
      router.push(href("/lab",new URLSearchParams({experiment:exp,version:pin,run:result.run_id})))
    } catch (e) { setError(e instanceof Error ? e.message : "Local execution failed.") }
    finally { setBusy(false) }
  }
  let view = children
  if ((!mounted && !explicit.size && path !== "/lab") || restoringSaved) view = <p className="workspace" role="status">Opening workspace…</p>
  else if (practice) view = <PracticeWorkspace key={practice} id={practice} path={path}/>
  else if (run && exp && (!selectedRun || selectedRun.error || runMismatch)) view = <p className="workspace" role="status">
    {runMismatch ? "This run belongs to a different experiment or plan version." : selectedRun?.error || "Checking the run and its experiment…"}
    {selectedRun?.error && <button onClick={() => setRefresh(v => v+1)}>Retry</button>}</p>
  else if (run && selectedRun?.value?.source === "platform" && path === "/reports") {
    view = <ControllerRecording key={run} run={run} report/>
  }
  else if (capture && level && !["/lab","/reports"].includes(path)) {
    view = <CaptureWorkspace key={path+"/"+level+"/"+capture} path={path} level={level} id={capture}/>
  }
  else if (exp && !run && (!customDemo || path!=="/reports") && ["/operator","/reports"].includes(path)) view = <section className="workspace">
    <h1>{path === "/operator" ? "Operator console" : "Scientific report"}</h1>
    <p>{runs.id === exp && runs.items.length ? "Choose a run for this experiment above." : "This experiment has no selected run."}</p>
    <Link href={href("/lab",context)}>Open Mission Control</Link></section>
  return <>
    <WorkbenchHeader path={path} context={serialized}/>
    <section className={styles.bar} aria-label="Experiment selection">
      <label className={styles.picker}><span>Active experiment</span>
        <select aria-label="Active experiment" value={practice ? "practice/"+practice : capture ? "capture/"+level+"/"+capture : exp} onChange={e => chooseExperiment(e.target.value)}>
          <option value="">Choose an experiment</option>
          {capture && !captures.some(c=>c.id===capture && String(c.level)===level) && <option value={"capture/"+level+"/"+capture}>Level {level} · {capture}</option>}
          {practice && !recordings.some(p=>p.practice_run_id===practice) && <option value={"practice/"+practice}>Practice · {practice}</option>}
          {recordings.length>0 && <optgroup label="Recorded agent practice">{recordings.map(p=><option key={p.practice_run_id} value={"practice/"+p.practice_run_id}>{p.title} · OpenAI / local mock</option>)}</optgroup>}
          {captures.length>0 && <optgroup label="Recorded UniteLabs runs">{captures.map(c=><option key={c.id} value={"capture/"+c.level+"/"+c.id}>
            Level {c.level} · {c.title} · {c.status} · {c.id.slice(0,8)}</option>)}</optgroup>}
          {packages.length>0 && <optgroup label="A15 approved packages">{packages.map(p=>{
            const id = "approved/"+p.revision+"/"+p.experiment_id+"/"+p.plan_version
            return <option key={id} value={id}>{p.slug} · {p.device_set} · {p.revision.slice(0,8)}</option>
          })}</optgroup>}
          {exp && !active && <option value={exp}>{exp}</option>}
          {inventory.map(e => <option key={e.experiment_id} value={e.experiment_id}>{e.title} · {e.experiment_id.slice(0,7)}</option>)}
        </select></label>
      {exp && (run || (runs.id === exp && runs.items.length>0)) && <label className={styles.picker}><span>Run</span><select aria-label="Active run" value={run} onChange={e=>chooseRun(e.target.value)}>
        <option value="">Plan workspace</option>
        {run && (runs.id !== exp || !runs.items.some(r=>r.run_id===run)) && <option value={run}>{run}</option>}
        {runs.id === exp && runs.items.map(r=><option key={r.run_id} value={r.run_id}>{r.run_id.slice(0,9)} · {r.status} · {r.plan_version.slice(0,12)}</option>)}
      </select></label>}
      <div className={styles.actions}>{practice ? <strong>Recorded practice · local mock instruments</strong> : capture ? <strong>Recorded replay · platform source</strong> : active && <strong>{active.mode === "local_mock" ? "Local mock" : "Platform experiment"}{version && <span title={version}> · {version.length>20 ? version.slice(0,12)+"…" : version}</span>}</strong>}
        {!customDemo && active?.mode === "local_mock" && path === "/lab" && <button type="button" disabled={busy} onClick={startLocal}>{busy ? "Starting…" : "Start local run"}</button>}
        {linkedCapture && <Link href={href("/lab",new URLSearchParams({level:String(linkedCapture.level),capture:linkedCapture.id}))}>
          Level {linkedCapture.level} platform recording</Link>}
        <Link className={styles.newExperiment} href="/studio?new=1" aria-label="New experiment"><span aria-hidden="true">＋</span> New experiment</Link></div>
      {error && <p role="alert">{error}</p>}
    </section>
    <main id="content" data-workspace={path} data-pitch={customDemo ? "midnight-express" : undefined}>
      {path === "/lab" && exp && !run && !capture && !customDemo && active?.mode === "platform" &&
        <ControllerLaunch key={exp+"/"+version} experiment={exp} version={version}/>}
      {path === "/lab" && run && !runMismatch && selectedRun?.value?.source === "platform" &&
        <ControllerRecording key={run} run={run} report={false}/>}
      {view}
      {exp && !customDemo && !capture && ["/plan","/chaos"].includes(path) && <ExperimentActivity experiment={exp} version={version} />}
    </main>
  </>
}
