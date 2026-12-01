# A09 Guardian integration

A02 calls `nightshift.guardian.validate(spec, plan, capabilities, state, *, schedule=None)` with v1 models. The same function accepts decoded JSON documents. Revalidate with A13's candidate before compiling. Only `passed` clears this gate. A missing catalog entry, unsupported physical guard, incomplete observation, or inconclusive quantity binding blocks approval. The result records the input plan version. All tests are local.

The foundation freezes the outer types but leaves the dictionaries below open. These are A09 fixture conventions for A04/A05/A06/A08 review. They do not change the v1 wire schema.

- A04 declares fields emitted to the official RESULT in `action.expected_effects.output_keys` (array of strings). Fields used in conditions come from the operator form or `expected_effects.outputs_schema` (object JSON Schema). A conditional reporter must cover the required result field on every exit. A declaration records plan coverage. A14 verifies actual values and provenance after execution.
- A04 links requirements by ID. For dimensional constraints, use `expected_effects.quantity_bindings = {"requirement-id": "parameter-name"}` when multiple parameters share a unit. The scalar is read from the actual parameter. A wait uses `parameters.duration_s`. Match one explicit device type in resources to the exact catalog command.
- A05 supplies the assigned catalog. Use local Draft 2020-12 command schemas. A05 property annotation `unit` and optional fixture annotation `x-sila-data-type` preserve a native unit and SDK dataType object. Matching registered schemas also call A05’s `validate_parameters`. The latter annotation enables the installed SDK 0.23 offline argument encoder. The actual SDK command retains its runtime validation. There is no live discovery in Guardian.
- A08 supplies connected, evidence-bearing LabState. The fixture uses flat resource keys such as `reader.carrier`, `bioshake.clamp`, `bioshake.idle`, `bioshake.eco_mode`, `hettich.door`, `hettich.standstill`, `vspin.initialized` and `vspin.homed`. Station and slot names follow DEVICES.md. `plate_masses_g` maps current plate IDs to measured masses. `balanced_pairs` is a list of observed pairs for protocols using prebalanced plates. A manual transfer has a form and `expected_effects.plate_move = {"plate": "P", "from": "IN_1", "to": "READER"}`. Record the move only after confirmation.
- A13 supplies one candidate interval per action. Starts and ends refer to a common origin, resource sets must match the plan, and windows are inclusive. Baseline intervals are comparison data. A13 owns dynamic scheduling and duration estimates.
- A06/A15 must bind every `guard.recheck` to an immediately pre-dispatch observation. The pure `guard_action` returns structured issues. An unresolved guard stops dispatch. The root nightshift package is absent from workflow deployment bundles. A06 must materialize equivalent checks or request a reviewed shared runtime implementation from the leads before enabling deployment.

For a measured balance limit, A04 links a `balance.check` computation with `parameters.max_difference_g` to the gram-valued source requirement and makes it a completion dependency of the spin. The guard checks the current occupants of both opposite slots and their measured masses even when the candidate passed preflight. For `guard.time`, call `guard_action(spec, plan, action_id, state, now_s=..., observed_times={anchor_id: {"start": ..., "end": ...}})` with actual seconds from a common run origin. Missing anchor observations block dispatch.

**Scope for integration.** Requirement IDs establish traceability. The guardian additionally checks supported unit/parameter bindings, explicitly requested full-plate reads, result declarations across branches, observed interlocks and candidate timing bounds. General scientific formulas and actual RESULT values require A14 evidence. The first transfer fixture covers manual moves. Unreviewed robot, loader and storage commands produce blocking guard issues pending A08/A06 bindings. Durations checked here are lower bounds. A13 owns instrument travel, ramp estimates and dynamic timing. A15 owns authorization and selection of fresh platform observations.

**Verification on foundation 4e945c6**

| Command | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q tests/a09` | 42 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` | 72 passed including organizer protected bytes |
| `ruff check nightshift/guardian tests/a09` | All checks passed with the cached Ruff 0.16.7 executable |
| `git diff --exit-code 4e945c6 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` | Exit 0 |

An additional offline import from the Git archive of A05 commit `4945bba` approved a corrected carrier fixture using the published catalog. It rejected a Hettich position supplied as Python `1.0` with `parameter.catalog`. A04, A08 and A13 integration remains fixture-based on this branch.

**Lead action.** Review and commit only `nightshift/guardian/`, `tests/a09/`, `.brain/status/A09.json` and this handoff from the A09 worktree. The Git index, object store and remote-tracking refs are outside the worker's writable roots. A01 can then integrate after A05, and coordinate the metadata spellings and runtime guard binding with A04/A06/A08/A13/A15.
