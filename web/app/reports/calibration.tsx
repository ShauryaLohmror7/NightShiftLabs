"use client"

import { CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts"
import { fields, finite } from "./measurements"

type Standard = { concentration: number; column: number; rowA?: number; rowB?: number; fitted?: number }

export function calibrationRows(plate: Record<string, unknown>): Standard[] {
  const { used, blank } = plate
  if (plate.protocol !== "L3" || (used !== "A" && used !== "B" && used !== "mean") || !finite(blank)) return []
  const background = blank
  const raw = fields(plate.raw)
  const readA = fields(raw.A)
  const readB = fields(raw.B)
  const fit = fields(plate.fit)

  function corrected(well: string) {
    const first = readA[well]
    const second = readB[well]
    let value = used === "B" ? second : first
    if (used === "mean") value = finite(first) && finite(second) ? first / 2 + second / 2 : undefined
    if (finite(value) && finite(value - background)) return value - background
  }

  // The official Level 3 map puts duplicate standards in A2:B9, from 10 to 80 ng/mL.
  const standards = Array.from({ length: 8 }, (_, index) => {
    const column = index + 2
    const concentration = (index + 1) * 10
    const fitted = finite(fit.slope) && finite(fit.intercept) ? fit.slope * concentration + fit.intercept : undefined
    return { concentration, column, rowA: corrected("A" + column), rowB: corrected("B" + column),
      fitted: finite(fitted) ? fitted : undefined }
  })
  return standards.some(row => row.rowA !== undefined || row.rowB !== undefined) ? standards : []
}

export function CalibrationPlot({ rows }: { rows: Standard[] }) {
  const hasFit = rows.some(row => row.fitted !== undefined)
  return <section>
    <p>{hasFit ? "Blank-corrected standard wells and the reported least-squares fit." : "Blank-corrected standard wells. Fit coefficients unavailable."}</p>
    <div role="img" aria-label="Blank-corrected optical density of duplicate calibration standards" className="report-plot">
      <ResponsiveContainer width="100%" height={280}>
        <ComposedChart data={rows} margin={{ top: 8, right: 28, bottom: 22, left: 16 }}>
          <CartesianGrid vertical={false} stroke="#cdd9d0"/>
          <XAxis dataKey="concentration" type="number" domain={[10, 80]} ticks={rows.map(row => row.concentration)}
            label={{ value: "Standard concentration (ng/mL)", position: "insideBottom", offset: -14 }}/>
          <YAxis width={72} domain={["auto", "auto"]} label={{ value: "Corrected OD", angle: -90, position: "insideLeft" }}/>
          <Tooltip/><Legend verticalAlign="top"/>
          {hasFit && <Line dataKey="fitted" name="Reported fit" stroke="#264b49" dot={false} strokeWidth={2} isAnimationActive={false}/>}
          <Scatter dataKey="rowA" name="Row A" fill="#087f83" isAnimationActive={false}/>
          <Scatter dataKey="rowB" name="Row B" fill="none" stroke="#b94d1e" shape="diamond" isAnimationActive={false}/>
        </ComposedChart>
      </ResponsiveContainer>
    </div>
    <details><summary>Calibration wells and exact values</summary><table>
      <thead><tr>{["Standard (ng/mL)", "Wells", "Row A · OD", "Row B · OD", "Fit · OD"].map(label =>
        <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.column}><th scope="row">{row.concentration}</th>
        <td>A{row.column}, B{row.column}</td><td>{row.rowA ?? "Missing"}</td><td>{row.rowB ?? "Missing"}</td>
        <td>{row.fitted ?? "Unavailable"}</td></tr>)}</tbody>
    </table></details>
  </section>
}
