# A03 intake handoff for A01, A02 and A04

Ready for lead review in the A03 worktree on `nightshift/A03`, based on `4e945c6`. The v1 schema, ownership and facade still match the locally visible integration commit `e1369b5`. Changes are in `nightshift/intake/`, `tests/a03/`, this handoff and `.brain/status/A03.json`. The managed worker has read access to the shared Git metadata. A01 owns the commit and integration.

## Integration

- A02 can call `nightshift.intake.extract_spec(experiment_id, protocol_text)` synchronously. Route nonempty `spec.ambiguities` to intake review. Blank text raises the canonical Pydantic validation error.
- A04/A09 can use `extract_intake(experiment_id, protocol_text)`. Its `.spec` matches the offline facade. Clauses link source excerpts to requirement IDs. Operator inputs retain field names, types, choice values and timing text. Relative windows carry the written anchor, offsets and tolerance. Quantitative comparisons carry strict or inclusive operators.
- `spec.output_keys` is the ordered union of top-level keys across stated result variants. Use `.result_shapes` for the individual shapes and source qualifiers. For example, the manual-read stop result adds `stopped`. Nested keys, units of unitless device settings and formulas retain their source context. Example result values supply no readings or device settings.
- For event-assisted intake, bind `event_extractor(create_response=client.responses.create, model=model, record_usage=usage_log.record)` in the authorized host and pass its two-argument callable to orchestration. Use the event-configured client with the caller's timeout and retry budget and the organizer's UsageLog for a timed run. Each returned response is recorded before parsing. The model can identify clauses and raise questions. Source text and quantities remain grounded in the protocol.
- The offline grammar covers the public formats and explicit practice declarations. Arbitrary natural-language requirements can remain in verbatim clauses without a structured relation. Empty ambiguities alone do not establish completeness, feasibility or authorization to execute. Scientific verification and action coverage belong to the downstream planner and Guardian.

## Verification

| Command from the A03 worktree root | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q tests/a03` | 38 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` | 68 passed, including published protected-byte checks |

Coverage includes complete public protocol fixtures 1–7, success/stop variants, independent practice requests, Unicode/CRLF spans, unsupported units, absent parameters, conditional forms, relative timing and invalid model citations. Model and usage paths were tested with local fakes. Live API behavior remains unverified. No device or platform access was used.

A01 can review and commit the four scoped paths, then run the same tests after integration. A02/A04 can consume the v1 facades immediately after the merge.
