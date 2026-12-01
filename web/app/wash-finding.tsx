export type WashCheck = {
  matches:boolean;mean_od:number;wells:number;above_limit:number;assay_passed:boolean;limit_od:number;
  reader_sequence:number;barcode_sequence:number;result_sequence:number
}
export function WashFinding({value}:{value:WashCheck}) {
  return <section aria-label="Independent wash calculation">
    <h3>Wash check</h3><p><strong>{value.assay_passed ? "Within wash limit" : "Wash limit exceeded"}</strong> · {value.above_limit} of {value.wells} wells above {value.limit_od} OD</p>
    <p>Mean {value.mean_od.toFixed(6)} OD. The calculation {value.matches ? "agrees with" : "differs from"} the reported RESULT.</p>
    <small>Barcode #{value.barcode_sequence} · Reader #{value.reader_sequence} · RESULT #{value.result_sequence}</small>
  </section>
}
