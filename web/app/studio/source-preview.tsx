function SectionBody({text,heading}:{text:string;heading:string}) {
  const lines = text.split("\n")
  const tableEnd = lines.findIndex(line => !line.startsWith("|") || !line.endsWith("|"))
  const count = tableEnd < 0 ? lines.length : tableEnd
  const cells = (line:string) => line.slice(1,-1).split("|").map(cell=>cell.trim())
  if (count < 3) return <pre>{text}</pre>
  const [headers,rule,...rows] = lines.slice(0,count).map(cells)
  if (rule.length !== headers.length || !rule.every(cell=>/^:?-{3,}:?$/.test(cell)) ||
      !rows.every(row=>row.length===headers.length)) return <pre>{text}</pre>
  const rest = lines.slice(count).join("\n").trim()
  return <><div className="studio-table-scroll" role="region" aria-label={heading} tabIndex={0}>
    <table aria-label={heading}><thead><tr>{headers.map((value,i)=><th key={i} scope="col">{value}</th>)}</tr></thead>
      <tbody>{rows.map((row,i)=><tr key={i}>{row.map((value,j)=><td key={j}>{value}</td>)}</tr>)}</tbody>
    </table></div>{rest && <pre>{rest}</pre>}</>
}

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
      <summary>{s.heading}</summary><SectionBody text={s.body} heading={s.heading}/></details>)}
  </aside>
}
