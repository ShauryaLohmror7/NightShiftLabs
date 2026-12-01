export function SourcePreview({text,title,edited}:{text:string;title:string;edited:boolean}) {
  const sections = text.split(/^## /m).slice(1).map(block=>{
    const newline=block.indexOf("\n")
    return {heading:block.slice(0,newline).trim(),body:block.slice(newline+1).trim()}
  })
  const purpose=sections.find(s=>s.heading==="Purpose")
  return <aside className="studio-preview" aria-label="Selected protocol overview">
    <p className="studio-mode">{edited ? "Edited document" : "Official challenge protocol"}</p>
    <h2>{title}</h2>
    {purpose && <p>{purpose.body.replace(/\s+/g," ")}</p>}
    {sections.filter(s=>s!==purpose).map((s,i)=><details key={i}>
      <summary>{s.heading}</summary><pre>{s.body}</pre></details>)}
  </aside>
}
