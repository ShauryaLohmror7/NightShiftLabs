# Local execution callbacks for A09, B01 and B02

A10 branch `nightshift/A10`, base `2c09591`. The two synchronous callbacks are ready for lead review. B02 already owns the execute and operator-response routes.

```python
from functools import partial
from nightshift.local_execution import respond_mock, start_mock

# In A09's Services constructor, bind to the same scope and local fixture as validate.
start_mock_callback = partial(start_mock, state=snapshot, device_set=scope)
services = Services(
    # Include the existing intake, planning, validation, stress and scheduling bindings.
    start_mock=start_mock_callback,
    respond_mock=respond_mock,
)
```

B02 calls `start_mock(store, run_id, plan)` immediately after creating the matching local run. Bind the optional keyword arguments for a configured bench. The default standalone fixture has one plate named fixture-plate at IN_1 and an extended reader carrier. The default catalog scope is the synthetic sim-1 example. Supply a fixture with observed shaker state for a shake. Each callback checks the run's source before writing. A09 should update its earlier tests that expect unset callbacks and HTTP 503 after wiring.

B02 calls `respond_mock(store, run_id, form_id, answers)`. Both callbacks participate in B04's transaction. The exact plan form, opaque form ID, actual submitted answers, per-run sequence and UTC event timestamps survive restart. The callback restores the pinned plan even when a newer revision exists. B02 owns HTTP idempotency receipts. B04 also records consumption per form for direct callback retries. A conflicting answer is rejected. A failure writing the final report rolls back the answer, observations and receipt together.

Supported actions include operator input and confirmed plate transfers, reader carrier and absorbance commands, BioShake clamp and timed shake, modeled waits, scalar equality conditions, bounded repeats on the same operator form, plate_mean, result.project and science.wash_result. Device outputs carry `source=local_mock` and `payload.basis=synthetic_fixture`. Operator answers and derived outputs have their own basis. The reader models an inert reference plate. Shakes and waits report modeled seconds. UTC timestamps record actual local event times. Timed windows, device-command repeats, unknown operations, unsupported reducers and missing interlock evidence block with a reason in `run.blocked`. The organizer's wash check uses the shaker and reader. Its catalog provides no washer device command.

A14 independently reduces the persisted action observations and assembles the v1 report with requirement evidence IDs. A full-plate fixture exceeded the supplied wash threshold at H12 and produced a completed run with failed scientific verification. A09 has an integration dependency for specs carrying an explicit OD quantity on the wash threshold. A04 binds it to `science.wash_result.threshold`. The inspected Guardian returns `requirement.quantity` because its compute-unit table lacks that mapping. A10 preserves this block. A09 can add the mapping in its own path and rerun the explicit-unit wash test.

## Practice evidence

The independent request was “Collect rack_label (text). Ask the operator to move plate fixture-plate from IN_1 to READER. Read B3, F7 at 492 nm. Calculate the mean absorbance. RESULT keys: rack_label, readings, mean.”

Actual A03 intake, A04 planning, A09 validation and B02 HTTP handlers ran against a temporary B04 SQLite file. The two forms collected rack-E9 and a transfer confirmation. A fresh API/store instance recovered the pending confirmation and replayed the earlier receipt. B03's finite SSE replay resumed after the saved sequence. The persisted synthetic observations were B3 = 0.0015 OD and F7 = 0.0067 OD. The recomputed local mean was 0.0041 OD. The final report carried local_mock provenance. No device or platform run was involved.

## Exact verification commands

The split checkout used the sibling A04 planner and crosscheck B02/B03/B04 packages read-only. Bytecode writing was disabled. The scoped command reported **14 passed**.

```sh
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.extend(["../A04/nightshift", "/Users/shaur/NightShiftLabs-crosscheck/nightshift"]); raise SystemExit(pytest.main(["-q", "--color=no", "--tb=short", "tests/a10/local_execution_test.py"]))'
```

The regression command reported **165 passed and 34 subtests passed**. It includes the protected-file checks.

```sh
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.extend(["../A04/nightshift", "/Users/shaur/NightShiftLabs-crosscheck/nightshift"]); raise SystemExit(pytest.main(["-c", "pytest.ini", "--import-mode=importlib", "--color=no", "-q", "tests/a10", "tests/a09", "tests/a14", "tests/foundation", "/Users/shaur/NightShiftLabs-crosscheck/nightshift/api/tests", "/Users/shaur/NightShiftLabs-crosscheck/nightshift/storage/tests"]))'
```

`/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check nightshift/local_execution tests/a10/local_execution_test.py` passed. In a combined checkout the focused command is `w01-hello-world/.venv/bin/python -m pytest -q tests/a10/local_execution_test.py`.

A01 can commit the seven files listed in the A10 status. The Git index and object store are outside this worker's permitted write roots.
