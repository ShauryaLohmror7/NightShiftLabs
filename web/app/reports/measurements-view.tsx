"use client"

import { calibrationRows, CalibrationPlot } from "./calibration"
import { useState } from "react"
import { CartesianGrid, Line, LineChart, ResponsiveContainer, XAxis, YAxis } from "recharts"
import { elapsedMinutes, fields, finite, fittedLine, plateColumns, plateRows, readsFor, textValue, wells, type Read } from "./measurements"

type Fields = Record<string, unknown>

function Plot({ title, data, xLabel, yLabel, join = true }: {
  title: string; data: { x: number; y: number | null }[]; xLabel: string; yLabel: string; join?: boolean
}) {
  return <div role="img" aria-label={title} className="report-plot">
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={data} margin={{ top: 16, right: 30, bottom: 24, left: 18 }} accessibilityLayer={false}>
        <CartesianGrid stroke="#d4ddd7" vertical={false}/>
        <XAxis type="number" domain={["dataMin", "dataMax"]} dataKey="x" tickCount={5}
          label={{ value: xLabel, position: "insideBottom", offset: -15 }}/>
        <YAxis type="number" domain={["auto", "auto"]} width={66}
          label={{ value: yLabel, angle: -90, position: "insideLeft" }}/>
        <Line dataKey="y" stroke="#086768" strokeWidth={join ? 2 : 0} dot={{ r: 4, fill: "#086768" }}
          isAnimationActive={false} connectNulls={false}/>
      </LineChart>
    </ResponsiveContainer>
  </div>
}

function Heatmap({ values, label, unit, flagged }: { values: Fields; label: string; unit: string; flagged: Set<string> }) {
  const measured = wells.map(well => values[well]).filter(finite)
  const [picked,setPicked] = useState<string>()
  if (!measured.length) return <p>No numeric well values reported for {label.toLowerCase()}.</p>
  const low = Math.min(...measured)
  const high = Math.max(...measured)
  const current = picked && finite(values[picked]) ? picked : wells.find(w=>finite(values[w]))!
  const format = (number:number) => Number(number.toPrecision(5)).toString()
  function moveFocus(e: React.KeyboardEvent<HTMLButtonElement>,i:number) {
    const stride:Record<string,number>={ArrowLeft:-1,ArrowRight:1,ArrowUp:-12,ArrowDown:12}
    const step = stride[e.key]
    if(!step) return
    e.preventDefault()
    for(let n=i+step;n>=0 && n<wells.length;n+=step){
      if(finite(values[wells[n]])){
        setPicked(wells[n])
        e.currentTarget.closest("section")?.querySelector<HTMLButtonElement>('[data-well="'+wells[n]+'"]')?.focus()
        break
      }
    }
  }
  return <section className="plate-explorer" aria-label={label+" interactive plate"}>
    <div className="plate-reading"><strong>{current}</strong>
      <output>{String(values[current])} {unit}</output><span>{flagged.has(current) ? "Above limit" : "Measured"}</span>
    </div>
    <div className="plate-case" role="group" aria-label="Select a measured well">
      <div className="plate-grid">
        <span/>{plateColumns.map(col=><span className="plate-axis" key={col}>{col}</span>)}
        {plateRows.map((row,r)=><div className="plate-grid-row" key={row}><span className="plate-axis">{row}</span>
          {plateColumns.map((col,c)=>{
            const well=row+col, value=values[well]
            if(!finite(value)) return <span className="well-missing" title={well+" · missing"} key={well}/>
            const amount = high===low ? 0 : (value-low)/(high-low)
            return <button type="button" className="well-disc" key={well} data-well={well}
              data-flagged={flagged.has(well) || undefined} aria-pressed={current===well}
              aria-label={well+" · "+value+" "+unit+(flagged.has(well) ? " · above limit" : "")}
              style={{backgroundColor:"hsl(173 44% "+(87-amount*65)+"%)"}}
              tabIndex={current===well ? 0 : -1} onClick={()=>setPicked(well)} onFocus={()=>setPicked(well)}
              onKeyDown={e=>moveFocus(e,r*12+c)}/>
          })}</div>)}
      </div>
    </div>
    <p className="plate-legend">{measured.length} measured wells · {format(low)} <span aria-hidden="true"/> {format(high)} {unit}
      {flagged.size>0 && <em>Orange ring · above limit</em>}</p>
    <details><summary>Exact values by well</summary>
    <div className="report-scroll" tabIndex={0} role="region" aria-label={label + " well table"}>
      <table className="report-plate"><caption>{label} ({unit})</caption>
        <thead><tr><th scope="col">Row</th>{plateColumns.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>{plateRows.map(row => <tr key={row}><th scope="row">{row}</th>{plateColumns.map(col => {
          const well = row + col
          const v = values[well]
          if (!finite(v)) return <td key={col} className="no-reading">{Object.hasOwn(values, well) && v !== null ? "Invalid" : "Missing"}</td>
          const intensity = high === low ? 0 : (v - low) / (high - low)
          const tone = Math.min(4, Math.floor(intensity * 5))
          return <td key={col} data-tone={tone}>{v}{flagged.has(well) && <small>Above limit</small>}</td>
        })}</tr>)}</tbody>
      </table>
    </div></details>
  </section>
}

function Kinetics({ reads, rates }: { reads: Read[]; rates: Fields }) {
  const available = wells.filter(well => reads.some(read => finite(read.readings[well])))
  const [chosen, setChosen] = useState(available[0])
  if (!available.length) return null
  const observations = reads.map((read, i) => ({ read, x: elapsedMinutes(reads, i), y: read.readings[chosen] }))
  const data = observations.flatMap(({ x, y }) => x === undefined ? [] : [{ x, y: finite(y) ? y : null }])
  return <section><h3>Kinetic trace</h3>
    <label>Well <select value={chosen} onChange={e => setChosen(e.target.value)}>{available.map(w => <option key={w}>{w}</option>)}</select></label>
    {Object.hasOwn(rates, chosen) && <p>Reported rate · {textValue(rates[chosen])} OD/min</p>}
    {data.some(p => p.y !== null)
      ? <Plot title={'Measured optical density of ' + chosen + ' against elapsed time'} data={data} join={data.length === observations.length} xLabel="Minutes since first read" yLabel="OD"/>
      : <p>No plottable timed observations.</p>}
    <details><summary>Read times and values for {chosen}</summary><table><caption>Kinetic observations</caption>
      <thead><tr>{["Read", "Actual start", "Elapsed (min)", "OD"].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody>{observations.map(({ read, x, y }, i) => <tr key={i}><th scope="row">{read.label}</th><td>{textValue(read.at)}</td><td>{textValue(x)}</td><td>{textValue(y)}</td></tr>)}</tbody>
    </table></details>
  </section>
}

function Standards({ plate }: { plate: Fields }) {
  const fit = fields(plate.fit)
  const standards = calibrationRows(plate)
  const data = fittedLine(plate)
  const samples = Object.entries(fields(plate.samples))
  return <section><h3>Standard curve</h3>
    <dl className="report-numbers">{[["Slope", fit.slope], ["Intercept", fit.intercept], ["R²", fit.r2],
      ["Blank (OD)", plate.blank], ["Read used", plate.used], ["Read difference (%)", plate.read_difference_pct]].map(([k, v]) =>
        <div key={String(k)}><dt>{String(k)}</dt><dd>{textValue(v)}</dd></div>)}</dl>
    {standards.length ? <CalibrationPlot rows={standards}/> : data.length > 0 ? <><p>Fitted OD across the reported sample concentration range.</p>
      <Plot title="Fitted standard curve over the sample concentration range" data={data} xLabel="Concentration (ng/mL)" yLabel="Fitted OD"/>
      <details><summary>Fitted values at range limits</summary><table><caption>Reported fit evaluated at the sample range limits</caption>
        <thead><tr><th scope="col">Concentration (ng/mL)</th><th scope="col">Fitted OD</th></tr></thead>
        <tbody>{data.map(p => <tr key={p.x}><th scope="row">{p.x}</th><td>{p.y}</td></tr>)}</tbody>
      </table></details></> : <p>Insufficient coefficients or concentrations to plot the fit.</p>}
    {samples.length > 0 && <div className="report-scroll"><table><caption>Sample quantification</caption>
      <thead><tr>{["Sample", "Mean (ng/mL)", "CV (%)", "Reported flags"].map(s => <th scope="col" key={s}>{s}</th>)}</tr></thead>
      <tbody>{samples.map(([id, value]) => { const s = fields(value)
        return <tr key={id}><th scope="row">{id}</th><td>{textValue(s.conc_ng_ml)}</td><td>{textValue(s.cv_pct)}</td>
          <td>{Array.isArray(s.flags) ? s.flags.map(textValue).join(", ") || "None" : "Missing"}</td></tr>
      })}</tbody></table></div>}
  </section>
}

function Plate({ plate }: { plate: Fields }) {
  const reads = readsFor(plate)
  const [selected, setSelected] = useState(0)
  const rates = fields(plate.rates)
  const layers = reads.map(read => ({ label: read.label, values: read.readings, unit: "OD" }))
  if (Object.keys(rates).length) layers.push({ label: "Well rates", values: rates, unit: "OD/min" })
  const layer = layers[selected]
  const flagged = new Set<string>(Array.isArray(plate.above_threshold) ? plate.above_threshold.filter((w): w is string => typeof w === "string") : [])
  const metrics = [["Plate", plate.plate], ["Barcode", plate.barcode], ["Wavelength (nm)", plate.wavelength_nm], ["Mean OD", plate.mean],
    ["Mean rate (OD/min)", plate.mean_rate], ["Assay result", typeof plate.passed === "boolean" ? plate.passed ? "Passed" : "Failed" : undefined],
    ["Wells above threshold", Array.isArray(plate.above_threshold) ? [...flagged].join(", ") || "None" : undefined]]
  return <>
    <dl className="report-numbers">{metrics.filter(([, v]) => v !== undefined).map(([label, value]) => <div key={String(label)}><dt>{String(label)}</dt><dd>{textValue(value)}</dd></div>)}</dl>
    {layer && <section><h3>Plate heatmap</h3>
      {layers.length > 1 && <label>Measurement <select value={selected} onChange={e => setSelected(Number(e.target.value))}>
        {layers.map((l, i) => <option key={i} value={i}>{l.label}</option>)}</select></label>}
      <Heatmap values={layer.values} label={layer.label} unit={layer.unit} flagged={flagged}/>
    </section>}
    {reads.some(read => read.at !== undefined) && <Kinetics reads={reads} rates={rates}/>}
    {(plate.fit !== undefined || plate.samples !== undefined) && <Standards plate={plate}/>}
    {!layer && plate.fit === undefined && plate.samples === undefined && <p>No plate measurements reported.</p>}
  </>
}

export function Measurements({ result }: { result: Fields }) {
  const [index, setIndex] = useState(0)
  const plates = Array.isArray(result.plates) ? result.plates.map(fields) : [result]
  return <section><h2>Measurements</h2>
    {plates.length > 1 && <label>Plate <select value={index} onChange={e => setIndex(Number(e.target.value))}>
      {plates.map((p, i) => <option key={i} value={i}>{textValue(p.plate ?? p.barcode ?? i + 1)}</option>)}</select></label>}
    {plates[index] ? <Plate key={index} plate={plates[index]}/> : <p>No plates reported.</p>}
  </section>
}
