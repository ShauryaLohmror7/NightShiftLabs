# Level 4 counterweight staging candidate

**Deployment decision:** keep the approved Sim1 baseline first. The local candidate saved **19.89 s (8.45%)** on the command clock and passed the failure tests. A15 can compare that margin against the real baseline's CW route durations and orchestration costs before deciding whether to queue a separate candidate.

The review patch is [stage-cw.patch](../../w05-lights-out/tests/parallel_candidate/stage-cw.patch). The test applies it to a disposable copy. The organizer's bundler excludes the entire `tests/` tree. On `nightshift/A04` at base `910c028`, the official planner still reconstructs the approved Level 4 package with SHA-256 `33ec13f207a41367ca7ec873fba628d41f3f5be3f2afeb0fdcb7e2b087a07821`. The candidate source/lock archive would have SHA-256 `c2678a01cb4f0e3a7d83bfa4f623eec0ed21093dd438b3ce16ca7001583e948c`. The patch file has SHA-256 `27051387ea1ce950e3a88d813e2b32aca7589bf0d577f3115d6b623b0ab7e44a`.

## Operation and ownership

The official procedure orders P1's mix, balanced spin, read and return. It requires CW in the opposite bucket for the spin and leaves its staging time open. The candidate confirms P1 on the idle shaker, CW at IN_2, initialized stationary VSpin, clear loader and both buckets, confirmed balance, and exclusive resources. It reserves P1 and the BioShake, then secures the clamp.

The workflow starts a timed shaker phase with only the immutable shaker service ID and run ID. The workflow retains one sequence of authoritative Bench checkpoints. It dispatches the PF400 move of CW from IN_2 to the Access2 stage. Only its validated placement and completed SAFE retreat allow the Access2 move to bucket 2. The robot uses the existing four teach points and existing device-scoped reservation. Its ticket includes the concurrent shaker claims. A fresh route check runs before each transfer. Only a successful shaker receipt and both CW acknowledgements allow the clamp release and P1 pickup. The remaining serial phases use the current bucket identities, balanced pair and reader state. Success produced ten acknowledged movements, P1 on OUT_1, CW on OUT_2, an empty retracted carrier, 96 observed fixture values and their mean.

The two branches have separate command evidence. The shake phase publishes its actual UTC start/end receipt as soon as the timed step returns. The authoritative ledger adds that event ID at the join. The resource reservation spans secure through release. Each transfer has a start event listing its resources and a completion linked to the reservation and placement receipt. An uncertain transfer supplies no completion. Its source and destination lose clearance and its plate location becomes unknown. A failed or cancelled stage stops dispatch, marks the ledger stale, holds the affected resources for reconciliation and awaits the independently started shake. A lost shake acknowledgement keeps P1 secured. The operator/controller reconciles before any subsequent run. This design assumes A15's existing exclusive workcell ownership.

## Local clock comparison

Seconds from setup with an immediate fixture barcode. Both variants executed their actual SDK workflow, phase and shared step bodies against local operator and SiLA endpoints. The timing probe round-tripped each mutable Bench phase argument through JSON and asserted there was at most one concurrent owner. The virtual clock advanced at endpoint completions. It also checked the actual source/destination inventory and both bucket occupants.

| Command window | Approved serial graph (s) | Candidate graph (s) |
| --- | ---: | ---: |
| P1 timed shake | 15.526–77.851 | 15.526–77.851 |
| PF400 stages CW | 98.902–105.022 | 15.526–21.645 |
| Access2 loads CW | 105.022–118.792 | 21.645–35.416 |
| Balanced VSpin run | 118.792–194.292 | 98.902–174.402 |
| Final carrier retraction complete | **235.504** | **215.613** |

The archived Sim1 Level 4 run `677eaf52-cc75-4313-a14a-605fa9659cdd` failed before emitting usable device-command timings. Calibration used Level 6 Sim1 observations through sequence 40 for startup, clamp commands and a 62.325 s timed shake (60 s at 600 rpm there, 500 rpm for Level 4). Level 7 Sim1 observations through sequence 425 supplied median complete PF400 routes, Access2 loads/unloads, carrier moves and reads. The PF400 proxy was 6.120 s per route and the Access2 load proxy was 13.771 s. The Level 4 spin was modeled at 75.500 s using its 1500 rpm, 60 s hold and the published ramp equation. Both variants use the same inputs. [Level 6 capture](../../evidence/platform/level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json) · [Level 7 capture](../../evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json) · [Device timing reference](../../DEVICES.md)

These estimates exclude queueing, human response, Prefect service latency and SDK snapshot persistence. The PF400 median represents multiple routes and starting SAFE poses. Reordering also changes the rail approach for the subsequent P1 pickup. Observed Level 4 route times and a server-backed candidate run are still needed to establish an end-to-end speedup. Two extra phase boundaries or changed arm travel totaling 19.89 s on the critical path would consume this modeled advantage.

## Reproduction and fault coverage

```sh
w05-lights-out/.venv/bin/python -B -m pytest --import-mode=importlib -q -s --color=no --tb=line w05-lights-out/tests tests/a07 tests/a08 tests/foundation/test_event_rules.py
```

**187 passed.** The isolated A/B test also reported **1 serial timing test and 30 candidate tests passed**. The candidate count includes all ten existing endpoint cases adapted to the new route order and safe hold after a lost shake acknowledgement. The tests exercised uncleared destinations, unknown CW, busy arm/loader, stale observations, unconfirmed balance, moving rotor, attempted P1 pickup while claimed, unconfirmed arm retreat, lost loader acknowledgement, external cancellation, shake/release/spin/read faults and a malformed shake receipt. A deliberately slow loader outlasted the shake and still delayed release and P1 movement until the join.

Ruff passed on the harness, patched workflow and patched endpoint tests. `git diff --exit-code HEAD -- w05-lights-out/src w05-lights-out/pyproject.toml w05-lights-out/uv.lock` and `git diff --check` exited 0. No live operations were performed.

The candidate changes `workflow.py`, `phase_03_mix.py`, `phase_02_transfer.py`, `workcell.py` and the endpoint expectations **inside the patch**. Only the patch, its test harness, this handoff and the A04 status belong in the worker diff. A01 owns the integration commit and any new source review. A15 owns the deployment decision after the baseline.
