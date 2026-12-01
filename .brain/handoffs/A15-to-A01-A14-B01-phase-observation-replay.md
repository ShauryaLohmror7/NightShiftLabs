# Phase observations in the v1 controller capture

The scoped diff is on `nightshift/A15` at base `d893959`. A01 retains the authenticated queue. All captures used here were temporary test fixtures. The existing per-run path and export CLI apply. After integration, A01 can poll the running job or refresh a terminal job before exporting. A consistent copy of an earlier database can only publish observations that the controller had already persisted.

## B01 replay

Read `events` in sequence order. The new top-level `run_id` is the same local controller job as `controller_run_id`. The filename and `platform_run_id` still use the exact remote ID. An observation keeps its controller event ID, action, plate, scoped device, incoming log ID, UTC and platform provenance.

| Emitter observation | Public replay |
| --- | --- |
| Transfer start | `action.requested` contains the emitted mover and any supplied route or reservation fields. Starting a move supplies no placement. |
| Accepted transfer completion | `plate.location.observed` carries the moved plate and route. W05 requires a consistent returned receipt, W07 requires the emitted post-move location to match, and W08 checks both. The receipt time drives placement when present. `emitted_kind` and `emitted_at` retain the outer record kind and time. VSpin bucket and STX slot movements require the appropriate loader or transfer port. |
| Transfer uncertainty | `workcell.transfer.uncertain` leaves B01's sparse twin stale. An explicit null in the moved plate's post-state also projects uncertainty. A requested destination cannot establish the plate's position. |
| Operator setup and inventory | `operator.setup.confirmed`, `workcell.inventory.confirmed` and `workcell.inventory.completed` retain their declared maps, checked barcodes and allowlisted resource fields. They are available in the canonical timeline. B01 at `03b886c` consumes sparse placements and resource updates for its twin. It does not interpret these inventory kinds as a full connected snapshot. |
| Scientific and phase records | Raw reader wells, phase read labels, cold and warm temperature values, spin settings, shake receipts, targets, offsets and missed reads retain their emitted kinds and values. A missed window with `read_started=false` supplies no acquisition. |

W05 service UUIDs require a successful model-specific helper completion for that UUID in the same authenticated workflow run. Those reviewed helpers check the assigned device set and connector model. An absent or conflicting binding withholds the UUID's observations. A later full log poll can establish the binding. W07's logical device keys are interpreted only in its reviewed package and retain their emitted spelling. W08 display names must match the controller's actual assigned set. Raw workflow-supplied run IDs, evidence IDs, arbitrary text, snapshots and embedded provenance never set the controller envelope.

Both a helper and its enclosing phase can emit the same physical move or read. They remain distinct source log IDs. A repeated poll of an existing log ID produces one event. Count acquisitions by the observed measurement, rather than counting both log records.

## A14 scientific replay

`curve.read` retains the explicit A/B label, plate barcode, read start, wavelength and raw well values from `CURVE_READ`. `curve.wait`, `curve.mix`, `curve.agreement` and `curve.operator_choice` retain only their defined fields. A phase read's `measurement_log_id` links to a helper acquisition only on a unique match of UTC start time, compatible identity, wavelength and all returned wells. A missing, conflicting or ambiguous match leaves the raw sources available separately. No label comes from row order or RESULT.

The existing A14 verifier validates both capture projections. Its current advanced checks still mark some history, timing and settings unverified. A14 owns consumption of the additional inputs. The exporter continues to require a separate verifier report for a scientific verdict.

## Verification

The 90 offline tests passed, including A14's timeline and replay checks, B01's Python capture importer, and its actual TypeScript wire validator and twin reducer. The JS test defaults to `web/node_modules`. For this run, `A15_TWIN_DEPS` pointed at temporary packages installed offline from the versions and integrity hashes in B01's lockfile.

```sh
w01-hello-world/.venv/bin/python -m pytest --color=no -q tests/a15/test_workflow_records.py tests/a15/test_queue.py tests/a15/test_export.py tests/a14/test_capture.py tests/foundation/test_workflow_evidence.py tests/foundation/test_evidence_archive.py
```

A01 can integrate the uncommitted changes listed in `.brain/status/A15.json`. The live workflow and instrument packages retain their reviewed revisions.
