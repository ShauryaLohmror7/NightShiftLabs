# Worker assignments

One owner per path. Roles may also write their own .brain/status/<ID>.json and uniquely prefixed <ID>-* notes under .brain/handoffs, blockers and gotchas. Workers create their own status at start, test, blocker and handoff. Include branch, state, changed paths, test command and result, dependencies and next action. Use fixtures while upstream work proceeds. Track branch and merge order in INTEGRATION.md. Additional shared paths go through the two leads. B01 owns remaining platform scaffold and allocates new paths on issue 1. B15 owns delivery scripts, A01 owns nightshift-verify.sh.

| Role | Owned paths | Inputs | Acceptance |
| --- | --- | --- | --- |
| A01 | `nightshift/contracts.py`<br>`contracts/v1`<br>`tests/foundation`<br>`scripts/nightshift-verify.sh`<br>`nightshift/__init__.py`<br>`.brain/TASKS.md`<br>`.brain/ARCHITECTURE.md`<br>`.brain/CONTRACTS.md`<br>`.brain/GOAL.md`<br>`.brain/DECISIONS.md`<br>`.brain/DEMO_SCRIPT.md`<br>`.brain/owners.json`<br>`.brain/INTEGRATION.md` | foundation | Contract fixtures parse and round-trip; no duplicate ownership; clean integration branch; official protected files unchanged. |
| A02 | `nightshift/orchestration`<br>`tests/a02` | A03 A04 A09 A10 A13 A15 | Test invalid plan repaired, no infinite loops, immutable requirements, blocked on repeated failure, event history and no live execution without authorization. |
| A03 | `nightshift/intake`<br>`tests/a03` | contracts | Fixture tests for Level 1/2/3/5/6/7 extraction, ambiguous request escalates, no invented parameters, result keys match full protocols. |
| A04 | `nightshift/planning`<br>`tests/a04` | A03 A05 | Valid plan fixture, JSON schema roundtrip, reject malformed/cyclic/unbounded plans, revision keeps required constraints. |
| A05 | `nightshift/capabilities`<br>`tests/a05` | DEVICES.md | Registry covers available documented commands, units, error types, team scoping; unknown command fails closed; no guessed methods. |
| A06 | `nightshift/compiler`<br>`tests/a06` | A04 A07 A08 | Generated generic workflow syntax/import checks; action mapping test; official check passes where available; no unsafe unsupported command or fake result. |
| A07 | `shared/src/shared/steps/bioshake`<br>`shared/src/shared/steps/reader`<br>`shared/src/shared/steps/hettich`<br>`shared/src/shared/steps/vspin`<br>`shared/src/shared/steps/stx`<br>`tests/a07` | A05 | Mock tests for device state, exact SDK API evidence, reject unsupported inputs, cleanup/guards, no other teams. |
| A08 | `nightshift/workcell`<br>`shared/src/shared/steps/robot`<br>`tests/a08` | A05 | No duplicate plate/occupancy, unknown position blocks action, valid transfer paths checked, interlocks respected, Level 4/6/7 primitives reusable. |
| A09 | `nightshift/guardian`<br>`tests/a09` | A04 A05 A08 | Boundary tests, including balance equality, unknown state blocked, schedule conflict rejected, missing required result flagged, structured issue returns source and action. |
| A10 | `nightshift/chaos`<br>`tests/a10` | A05 | Repeatable seeded scenario, failing baseline detected, safe outcome validated, no fake platform success, same interface as mock operations. |
| A11 | `nightshift/resilience`<br>`tests/a11` | A05 A10 A12 | At least documented cycle error, missing state and transient failure tests; unknown outcome never blindly retried; bounded tests and structured reports. |
| A12 | `nightshift/recovery`<br>`tests/a12` | A05 A10 | Test documented error, unknown outcome, retries exhausted, operator needed; posterior math test only if meaningful; deterministic stop overrides estimates. |
| A13 | `nightshift/scheduling`<br>`tests/a13` | A04 A08 A09 | Tests for infeasibility, balancing, concurrency, kinetic windows, five-plate windows, valid vs sequential comparison; no shortened mandatory durations. |
| A14 | `shared/src/shared/library/science`<br>`nightshift/verification`<br>`tests/a14` | ExperimentSpec, ExecutionEvent | Hand-computed fixtures; missing/NaN/out-of-range data fails or flagged; exact RESULT keys from protocols; report actual inputs and results. |
| A15 | `nightshift/controller`<br>`w02-wash-check`<br>`workflow-template.code-workspace`<br>`tests/a15` | A07 A14, team assignment | Real completed Level 1 run with correct RESULT, team/device set, check_device, operator steps and official check; preserve evidence; serialize live runs. |
| B01 | `web/app/layout.tsx`<br>`web/src/client`<br>`web/app/api` | schema catalog | TS schema matches Python; fixture and live mode clearly separated; one stable integration branch; working dev command and production build. |
| B02 | `nightshift/api` | A02 A15 B03 B04 | API contract tests, invalid inputs, idempotency, pending form validation, no live command from mock request; no keys sent to browser. |
| B03 | `nightshift/events` | ExecutionEvent | Replay, duplicate event, disconnect/resume and stale-state tests; actual event source retained; UI fixture stream matches contract. |
| B04 | `nightshift/storage` | wire contracts | Restart roundtrip, unique event IDs, transaction rollback, immutable requirements/version lineage, no secrets stored in logs. |
| B05 | `web/package.json`<br>`web/package-lock.json`<br>`web/app/page.tsx`<br>`web/app/platform.css`<br>`web/public/landing` | B01 | Production build, keyboard/reduced motion, projector/mobile, premium design not AI slop, shader fallback, actual route to studio, no unsupported external dependency. |
| B06 | `web/app/studio` | B01 B02 B05 | Playwright or component test for input -> plan, API error, invalid file, loading and retry; no fabricated execution. |
| B07 | `web/app/plan` | B01 B02 B05 | Graph updates by plan version; branches/loops depicted accurately; fixture correction shown; keyboard/list fallback and API integration. |
| B08 | `web/app/chaos` | B01 B02 B05 | Failed -> revised -> re-tested scenario view, blocked vs passed outcomes, source badges, no made-up metrics. |
| B09 | `web/app/lab` | B01 B05 B10 | Six device/station scene, fallback, reduced motion, stable FPS, correct labels, no misleading exact physical rendering. |
| B10 | `web/src/workcell` | B03 A08 | Replay deterministic positions, stale/unknown handling, observed vs predicted distinction, smooth transitions and no WebGL dependency for logic. |
| B11 | `web/app/operator` | B01 B02 B05 | Level 2/5 fixture forms, invalid responses blocked, no duplicate submits, keyboard use, clear safe stop and pending states. |
| B12 | `web/app/schedule` | B01 B02 A13 | Correct timeline labels, overlapping resources flagged, no invented time savings, fixture and actual mode integration. |
| B13 | `web/app/reports` | B01 B02 A14 | Missing/failed/unverified vs pass distinct, graph from real data, accessible table fallback, traceability and report view. |
| B14 | `tests/platform` | B02 A15 | Unit/integration/E2E gates documented, actual usage and attempts captured, required transcript/usage locations, no fabricated numbers or protected edits. |
| B15 | `web/e2e`<br>`scripts/nightshift-delivery.sh`<br>`SUBMISSION.md` | B14 A15 | Production build, mock E2E and real run evidence separately labelled, clean clone reproduction, sanitized logs, official ZIP checklist and demo fallback. |

Follow-up assignments and level-specific acceptance gates are in .brain/handoffs/A01-known-level-work.md. The machine-readable owner map includes the added packages.
