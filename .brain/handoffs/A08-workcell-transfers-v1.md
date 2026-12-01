# A08 workcell transfers for A01, A06, A07, A09, A13, A15, B03, B09 and B10

Branch `nightshift/A08` is based on `4e945c6`. The two Python packages, tests and fixture are ready for lead review. The cached integration contract matches the foundation. The A05 capability handoff and A09 resource-key conventions informed this implementation. All execution evidence from A08 is local.

## State and transfer rules

Import `Transfer`, `TransferError`, `inventory`, `validate_transfer` and `Workcell` from `nightshift.workcell`. Construct the initial plate map with `inventory(placements, empty)` so duplicate identities are caught before conversion to a dictionary. Use official history positions for the inventory. A plate can have a null location. Store confirmed empty locations in `resource_states["workcell.empty_locations"]`; an omitted location has unknown occupancy. Optional `plate_barcodes` binds unique observed barcode strings to stable plate IDs across moves.

A09 calls `validate_transfer(state, Transfer(plate, source, destination, mover))`. It returns normally for a legal move or raises `TransferError` with `field`, `expected` and `actual`. A13 can use `move.resources` for exclusive endpoint, device and mover claims. Resource names follow A05. A07/A15 should publish the following guard values from actual command completions or observations.

| Access | Evidence in resource_states |
| --- | --- |
| PF400 | `robot.homed=true` after this run’s home, `robot.gripper="empty"`, `robot.pose="HOME"` or `"SAFE_<station>"` |
| Reader / BioShake | `reader.carrier="extended"`; `bioshake.clamp="released"` and `bioshake.idle=true` |
| Hettich | `hettich.standstill=true`, `hettich.position=1` or `2` matching the requested position, `hettich.door="open"`. The instrument phase indexes before opening the door. |
| Access2 | `vspin.loader="idle"`. Internal loader moves additionally require `vspin.initialized=true` and `vspin.standstill=true`. |
| STX | `stx.handler="idle"`. Internal storage moves additionally require `stx.initialized=true`. A07 owns the organizer’s `sync_for()` immediately before every simulated load/unload. |

Robot routes use the nine documented nests. Hettich history identifies the selected rotor position directly. Internal VSpin moves use mover `vspin` between loader and bucket. Internal STX moves use mover `stx` between transfer station and slot. The controller supplies the actual setup and plate IDs. Scientific eligibility for a spin, including partner balance, remains with A09.

## Controller and event binding

1. Instantiate `Workcell(run_id, plan_version, initial_lab_state, after=cursor)` from a quiescent observed checkpoint. Reserve one controller per run/workcell. Persist events and enforce the complete sequence and idempotency in B03/B04/A15. The projector consumes an ordered workcell-event subset and allows unrelated sequence numbers between records.
2. Submit a canonical `ExecutionEvent` to `cell.record(event)`. Every returned event contains `payload.state`, a complete v1 LabState, with the original source. `cell.snapshot()` is a detached copy. A `workcell.transfer.started` event carries `action_id`, `plate_id`, and `payload={"from": ..., "to": ..., "mover": ...}`. It reserves resources atomically and preserves the last observed location. B10 can show the action in progress using those endpoints.
3. For robot dispatch, use the bundled `shared.steps.robot.home_robot(device, state_dict)` once per run and apply its returned resource observations. Then use `transfer_plate(device, started_event.model_dump(mode="json"), profile, grip_speed)` in a phase. A06/A15 must bind a current reservation and supply the motion profile (integer) and grip speed (float percent). The PF400 step resolves all eight taught poses on the assigned arm before motion. It holds a process-local per-set lock through retreat and consumes each reservation once per run within that process. The controller owns exclusion and duplicate suppression across workers and restarts. Deployable code imports `shared`; the root projector runs on the controller side.
4. Only after confirmed step or loader return, record `workcell.transfer.completed` with the same action, device and plate identities and `payload.start_event_id` set to the reservation event ID. Pass the robot step’s returned dictionary in `payload.receipt` to preserve the observed placement time. With no receipt, history uses the command-completion event timestamp. The returned `payload.history` provides the official plate/from/to/at fields.
5. On a timeout, cancellation or ambiguous result, record `workcell.transfer.uncertain` with the same identity and start event ID. A lost connection or an observed change to a reserved device also invalidates in-flight locations. Affected plates become null, the snapshot becomes stale or disconnected, and progress requires reconciliation. Supply fresh observations with `workcell.reconciled`, using a complete connected LabState as `payload.state` with the event timestamp, stable plate IDs and evidence. Ordinary interlock observations use `workcell.resources.observed` with `payload.resources`. B09/B10 can replay `tests/a08/fixtures/uncertain-transfer.json` offline.

## Verification and integration

| Command | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q tests/a08 --color=no` | 75 passed with local observations and mocked SDK transport |
| `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests --color=no` | 105 passed on the A08 branch, including protected-byte checks |
| `ruff check nightshift/workcell shared/src/shared/steps/robot tests/a08` | Passed with cached Ruff 0.16.7 |
| `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` | Exit 0 |

A01 should review and commit the paths in `.brain/status/A08.json`. Git metadata is outside this worker’s writable roots. A06/A09/A13 and B03/B10 can bind the public interfaces after integration. Platform exercise belongs to A15’s exclusive queue.
