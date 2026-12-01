# Level 6 kinetic read for A01 and A15

`nightshift/A08` has the new package, lock and tests under `w07-kinetic-read/` on base `95e0855`. The workflow imports A01's shipped evidence helper from `654aeeb`. A01 owns the workspace-folder entry, integration commit and review. A15 owns deployment and execution on the assigned simulator.

The workflow accepts the official single barcode form. The prompt confirms P1, CW, their start nests and their balance. Separate SDK mix and prewarm phases run via `asyncio.gather`. The settle spin follows the completed shake and the first qualifying temperature observation. CW remains in VSpin bucket 2 between the four quick spins. The sample uses the STX transfer station and cassette 1 level 1 between reads. Success and known timing misses return P1 to OUT_1 and CW to OUT_2, retract the empty reader carrier and leave the Hettich door closed and shaker clamp released. An ambiguous transfer stops the workflow for reconciliation.

Read targets are absolute UTC offsets of 300, 600, 900 and 1200 seconds from the first measurement call. The initial preparation allowance is 150 seconds. Subsequent cycles use the preceding observed preparation duration plus 15 seconds, and compensate up to 15 seconds of measured SDK dispatch latency. A07 captures actual command start times. A14 computes all 96 least-squares OD/min rates and their mean from those timestamps. The inclusive tolerance is 30 seconds. A late observation is logged and a missed window suppresses the successful RESULT line.

The workflow uses `shared.utils.evidence.emit_event` for transfer, interlock, temperature, timing, spin and measurement observations. A successful transfer event contains the plate, mover, source, destination and placement timestamp. Token synchronization creates no sample history. A07's temperature step returns its timestamped trace on reaching threshold, so temperature events are published together at that point. Real-time transport and physical temperature throughout transit have not been verified. The guard uses the maintained 37 °C setpoint and latest qualifying stream sample.

## Verification

The worker base predates A01's evidence helper. To reproduce this exact dependency combination, run the following from the A08 worktree. On the integrated branch `PYTHONPATH` is unnecessary.

```sh
mkdir -p /tmp/a08-654aeeb
git archive 654aeeb shared/src/shared | tar xf - -C /tmp/a08-654aeeb
export PYTHONPATH=/tmp/a08-654aeeb/shared/src
w07-kinetic-read/.venv/bin/python -m pytest -q --color=no w07-kinetic-read/tests
w07-kinetic-read/.venv/bin/python -m pytest -q --color=no w07-kinetic-read/tests tests/a07 tests/a08 tests/a14 tests/foundation/test_event_rules.py
```

- **11 workflow tests passed.** The virtual clock exercises exact target starts with stable dispatch latency, irregular actual starts, the inclusive boundary, missed windows before and after read dispatch, unknown robot outcomes, a missing qualifying temperature, actual temperature subscription teardown, organizer STX token correction, and nonlinear per-well regression. The happy path checks the complete ordered movement history for both plates and output states.
- **222 tests passed** in the combined workflow, A07/A08/A14 and organizer-rule suite. The tests execute SDK workflow/phase wrappers with local context; the Prefect network engine and device transport are outside this run. This worker cannot bind a localhost port for a Prefect test server.
- `UV_CACHE_DIR=/tmp/a08-kinetic-uv UV_LINK_MODE=copy uv sync --offline --frozen --extra test --project w07-kinetic-read` succeeded using cached locked wheels. `UV_CACHE_DIR=/tmp/a08-kinetic-uv uv lock --offline --check --project w07-kinetic-read` passed. The package uses SDK 0.23.0.
- `ruff check w07-kinetic-read/src w07-kinetic-read/tests` and `ruff format --check w07-kinetic-read/src w07-kinetic-read/tests` passed with Ruff 0.16.7. The local organizer bundle builder included the lock and A01 shared dependency; its Level 6 entrypoint imported from the extracted archive.
- `w07-kinetic-read/.venv/bin/python scripts/check.py` passed all Level 6 and protected-file checks. Its overall exit was 1 for the absent worker .env and SUBMISSION.md. No platform credentials or device connections were used.

The linked Git index is outside this worker's writable roots. The work is uncommitted for A01. Actual Prefect timeline overlap, platform read timings, connector receipts and final simulator state require an authorized A15 run from the official scored start state.
