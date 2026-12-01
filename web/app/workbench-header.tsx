"use client"

import Link from "next/link"
import {useEffect, useRef, useState} from "react"
import {Activity, ArrowUpRight, Boxes, ChartNoAxesCombined, ChevronDown, ClipboardList, FileChartColumn, FlaskConical, GitBranch, Layers3, Microscope, RadioTower, Search, X} from "lucide-react"
import css from "./workbench-header.module.css"

const primary = [
  {url:"/studio",name:"Studio",label:"Protocol Studio",icon:FlaskConical},
  {url:"/chaos",name:"ChaosLab",label:"ChaosLab",icon:Activity},
  {url:"/lab",name:"Mission Control",label:"Mission Control",icon:RadioTower},
]
const shortcuts = [
  {url:"/plan",name:"Planner",icon:GitBranch,group:"Experiment"},
  {url:"/schedule",name:"Optimizer",icon:ChartNoAxesCombined,group:"Experiment"},
  {url:"/operator",name:"Operator Console",icon:ClipboardList,group:"Experiment"},
  {url:"/reports",name:"Results",icon:FileChartColumn,group:"Experiment"},
  {url:"/levels",name:"Benchmark center",icon:Layers3,group:"Reference"},
  {url:"/demo",name:"Evidence desk",icon:Microscope,group:"Reference"},
]
export function WorkbenchHeader({path,context=""}: {path:string;context?:string}) {
  const panel=useRef<HTMLDialogElement>(null)
  const trigger=useRef<HTMLButtonElement>(null)
  const input=useRef<HTMLInputElement>(null)
  const [query,setQuery]=useState("")
  const [open,setOpen]=useState(false)
  const active=shortcuts.find(s=>path===s.url || path.startsWith(s.url+"/"))
  function close(){panel.current?.close()}
  function show(){setQuery("");panel.current?.showModal();setOpen(true);input.current?.focus()}
  useEffect(()=>{
    function key(e:KeyboardEvent){
      if((e.metaKey||e.ctrlKey) && e.key.toLowerCase()==="k"){
        e.preventDefault()
        if(panel.current?.open) panel.current.close()
        else show()
      }
    }
    window.addEventListener("keydown",key)
    return ()=>window.removeEventListener("keydown",key)
  },[])
  const options=shortcuts.filter(s=>(s.name+" "+s.group).toLowerCase().includes(query.trim().toLowerCase()))
  function to(url:string){return context && url!=="/levels" && url!=="/demo" ? url+"?"+context : url}
  return <header className={css.shell}>
    <div className={css.row}>
      <Link href="/" className={css.wordmark} aria-label="Nightshift Labs home"><span className={css.mark} aria-hidden="true"><i/><i/><i/></span>Nightshift <b>Labs</b></Link>
      <nav className={css.primary} aria-label="Experiment workflow">{primary.map(({url,name,label,icon:Icon})=><Link key={url}
        href={to(url)} aria-label={label} aria-current={path===url ? "page" : undefined}><Icon size={17} strokeWidth={1.7}/>{name}</Link>)}
        <dialog aria-label="Workspace tools" ref={panel} className={css.palette} onClick={e=>{if(e.target===panel.current)close()}} onClose={()=>{setOpen(false);trigger.current?.focus()}}>
          <div className={css.inside}><div className={css.search}><Search size={19}/><input autoComplete="off" ref={input}
            aria-label="Find a workspace tool" placeholder="Find a workspace tool…" value={query} onChange={e=>setQuery(e.target.value)}
            onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();panel.current?.querySelector<HTMLAnchorElement>("a")?.focus()}}}/>
            <button type="button" aria-label="Close tools" onClick={close}><X size={18}/></button></div>
          {["Experiment","Reference"].map(group=>{
            const rows=options.filter(s=>s.group===group)
            return rows.length>0 && <section key={group}><h2>{group}</h2>{rows.map(({url,name,icon:Icon})=><Link key={url} href={to(url)} onClick={close}
              aria-current={active?.url===url?"page":undefined}><Icon size={18}/><span>{name}</span><ArrowUpRight size={14}/></Link>)}</section>
          })}
          {!options.length && <p>No matching tools.</p>}</div>
        </dialog>
      </nav>
      <button ref={trigger} className={css.tools} type="button" aria-label="Workspace tools" aria-expanded={open} onClick={show}>
        {active ? <Boxes size={16}/> : <Search size={16}/>}<span>{active?.name ?? "Tools"}</span><kbd>⌘ K</kbd><ChevronDown size={13}/>
      </button>
    </div>
  </header>
}
