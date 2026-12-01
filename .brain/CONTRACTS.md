# Wire contract v1

A01 owns nightshift/contracts.py. Export with `uv run --project w01-hello-world --frozen python -m nightshift.contracts`. The catalog is contracts/v1/schema.json. Select a named definition under $defs and keep the catalog as the reference root. contracts/v1/fixtures/<Type>.json holds an individual example of every public document. All examples describe a synthetic, local carrier check. The sim-1 catalog example supplies a test value only. A15 resolves the actual assignment from the controller configuration.

| Document | Boundary |
| --- | --- |
| ExperimentSpec | Immutable protocol text and requirements, half-open Unicode code point offsets in that text, quantities, original output keys and unresolved questions |
| WorkflowPlan | Version unique within the experiment, immutable parent, reason and evidence. Device/compute/wait/operator actions, typed branches, finite iteration cap, time anchors, resource claims, forms and expected effects. Dependencies and conditional references form a DAG. An action can test its own output only for its bounded repeat. |
| DeviceCapability | One command for one device type in an assigned set, JSON Schema for all parameters, declared errors and source. A05 resolves service IDs at the device boundary. |
| LabState | Time, provenance, connection status, per-plate location, device state and evidence. Null means unknown. |
| ValidationIssue / ValidationResult | Rule and action, expected/actual, source, remediation and severity. Unknowns block approval. A09 owns scientific and cross-document validation. |
| FaultScenario | One local injection site, named fault, source and expected response. Label synthetic transport errors explicitly. |
| Schedule | Baseline and candidate resource intervals in seconds from a common run origin. State whether measured or estimated. A13 checks timing and feasibility. |
| ExecutionEvent | Unique event_id, run_id, positive per-run sequence, UTC timestamp, source, kind, plan version, optional device/action/plate and JSON payload. Persist before streaming. |
| ExperimentResult | Execution status, scientific verdict, per-requirement evidence IDs and the protocol's result payload. Use result alone for the official RESULT line. |
| ErrorEnvelope | Stable code, human message, optional structured issues. |

Consumers accept RFC 3339 UTC timestamps. Use seconds for schedule offsets, explicit named units for quantities and the SDK-declared units for device parameters. A03 requests clarification for unsupported units. JSON Schema validates structure. The Python models also reject bad source spans, cycles, self-parenting and contradictory verdicts. Validate server-side before persistence. A09 resolves device parameters, output coverage and state checks against current catalog and evidence. Compile only reviewed operation names and form schemas.

## HTTP agreement for B01 and B02

All paths have prefix /api. Browser calls are same-origin. A server-side local backend binds to loopback by default. Local application experiment and run IDs are opaque and distinct from SDK run IDs. Run status values are queued, running, awaiting_operator, completed, stopped, failed or blocked. Include provenance throughout. JSON request and response shapes follow these definitions.

| Method and path | Request | Success |
| --- | --- | --- |
| POST /experiments | {protocol_text, mode: local_mock or platform} | 201 {experiment_id, mode, protocol_text} |
| GET /experiments/{id} | | 200 creation object plus spec: ExperimentSpec or null |
| POST /experiments/{id}/plan | {} or {parent_version, reason} | 201 WorkflowPlan |
| GET /experiments/{id}/versions | | 200 {versions: WorkflowPlan[]} oldest first |
| POST /experiments/{id}/validate | {plan_version} | 200 ValidationResult including blocked or failed verdicts |
| POST /experiments/{id}/stress-test | {plan_version} | 200 {plan_version, source: local_mock, scenarios: [{scenario: FaultScenario, outcome: passed/failed/blocked, evidence_ids: string[]}]} |
| GET /experiments/{id}/schedule?plan_version=… | | 200 Schedule |
| POST /experiments/{id}/execute | {plan_version}, Idempotency-Key header | 202 {run_id, plan_version, source, status}; platform requires A15 authorization and approved version |
| GET /runs/{id} | | 200 {run_id, plan_version, source, status, pending_form: null or {form_id, prompt, fields_schema}} |
| GET /runs/{id}/events | SSE, Last-Event-ID integer sequence | emit JSON ExecutionEvent as data and sequence as SSE id, strictly after the cursor, same order as storage |
| POST /runs/{id}/operator-responses | {form_id, answers}, Idempotency-Key header | 200 run snapshot after acceptance |
| GET /runs/{id}/report | | 200 ExperimentResult, 409 until available |

Use ErrorEnvelope for 403 unauthorized, 404 unknown ID, 409 stale version/form or idempotency conflict, 422 invalid payload and 503 unavailable dependency. Scope keys by caller, endpoint and experiment/run. Retrying an identical accepted request returns the previous receipt. A changed payload under the same key returns 409. Validate the pending form and consume it once. B01/B02 own transport details within this agreement and flag required changes in GitHub issue 1 before changing shared types.

## Python integration entry points

Worker packages export their public facade from __init__.py. Start with these synchronous pure functions unless marked async; worker-specific helpers stay private. Return the canonical wire models directly. During development pass fixture instances through the same signatures. Report any required signature extension on issue 1.

| Owner | Interface for the first slice |
| --- | --- |
| A03 | nightshift.intake.extract_spec(experiment_id, protocol_text) → ExperimentSpec |
| A04 | nightshift.planning.build_plan(spec, capabilities, *, previous=None, issues=()) → WorkflowPlan |
| A05 | nightshift.capabilities.catalog(device_set) → tuple of DeviceCapability |
| A09 | nightshift.guardian.validate(spec, plan, capabilities, state, *, schedule=None) → ValidationResult |
| A13 | nightshift.scheduling.schedule(plan, state) → Schedule or structured infeasibility |
| A06 | nightshift.compiler.compile_plan(spec, plan, validation, output_dir) → paths and action-to-code mapping; unsupported operations return a structured error |
| A07 | shared.steps.bioshake exposes secure_clamp(device), shake_plate(device, speed_rpm, duration_s, acceleration_s), release_clamp(device). shared.steps.reader exposes extend_carrier(device), retract_carrier(device), read_absorbance(device, wells) → well-to-OD mapping. All are async steps. |
| A14 | shared.library.science.wash_result(barcode, readings, threshold, wavelength_nm) → official result dictionary; recompute from all 96 actual wells |
| A15 | Queue requests address an immutable plan version, controller authorization and idempotency key. A15/B02 agree call mechanics before wiring platform execution. |

A10/A11/A12 exchange FaultScenario, WorkflowPlan and evidence IDs. B01 owns generated client and B02 binds the routes above. A08 emits observed LabState. Changes between first-slice adapters should be documented in the owning handoff before integration.
