import type { ExperimentSpec } from "../../src/client/contracts.generated"

export function Requirements({ spec }: { spec: ExperimentSpec }) {
  return <div className="studio-requirements">
    {spec.requirements.length ? <ol>{spec.requirements.map(({ requirement_id, source, quantity }) =>
      <li key={requirement_id}>
        <code>{requirement_id}</code>
        <blockquote>{source.quote}</blockquote>
        {quantity && <p>Quantity <strong>{quantity.value} {quantity.unit}</strong></p>}
      </li>
    )}</ol> : <p>The specification contains no extracted requirements.</p>}
    <h3>Requested outputs</h3>
    {spec.output_keys.length ? <ul>{spec.output_keys.map(key =>
      <li key={key}><code>{key}</code></li>
    )}</ul> : <p>No output keys specified.</p>}
    {!!spec.ambiguities?.length && <>
      <h3>Needs clarification</h3>
      <ul>{spec.ambiguities.map((question, index) => <li key={index}>{question}</li>)}</ul>
    </>}
  </div>
}
