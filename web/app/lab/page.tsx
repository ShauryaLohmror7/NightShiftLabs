const stations = [
  ["HETTICH", "SBS 300 rotor door", 950], ["VSPIN_LOADER", "Access2 loader", 550],
  ["READER", "Infinite 200 Pro carrier", 150], ["BIOSHAKE", "Plate shaker", -110],
  ["OUT_2", "Output nest 2", -295], ["OUT_1", "Output nest 1", -430],
  ["IN_2", "Input nest 2", -565], ["IN_1", "Input nest 1", -700],
  ["STX_TRANSFER", "Incubator transfer station", -950],
] as const

export default function Lab() {
  return <section className="workspace"><p className="overline">Station reference</p>
    <h1>The workcell</h1><p>Stations along the PF400 rail, ordered from the centrifuge to the incubator. Select a run to see observed plate positions when run evidence is available.</p>
    <table><caption>Workcell geometry from the event device reference</caption><thead><tr>
      <th scope="col">Station</th><th scope="col">Device or nest</th><th scope="col">Bench Y (mm)</th>
    </tr></thead><tbody>{stations.map(([id, name, y]) => <tr key={id}><th scope="row">{id}</th><td>{name}</td><td>{y}</td></tr>)}</tbody></table>
  </section>
}
