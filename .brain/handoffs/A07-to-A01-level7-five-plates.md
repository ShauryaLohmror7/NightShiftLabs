# Level 7 handoff to A01 and A15

Branch `nightshift/A07`, base `e475b80`. A01 reassigned this package to A07. A13 retains its independent scheduler assignment. Review `w08-five-plates/`, this note, and `.brain/status/A07.json`. The zero-argument entrypoint is `workflow.py:five_plates_flow`, display name `Level 7`. A01 owns the workspace entry and commit. A15 owns live execution.

## Run behavior

- One initial form binds five distinct barcodes to P1 through P5 in their original slots. The workflow derives device names from the assigned set. It starts the Hettich at 37 °C, initializes the STX at 5% CO2, initializes the VSpin/Access2, and homes both the VSpin and the assigned PF400.
- Process three balanced pairs in order: P1/P2, P3/P4 and P5/CW. Before each Hettich start the phase verifies both occupants, a closed door and standstill, and obtains a fresh temperature report of at least 36.5 °C. Both centrifuges use the protocol settings. Spin timestamps and settings come from A07 receipts.
- The A08 validator checks each route, source, empty destination, device interlocks and resource claims. Robot commands receive single-use, run-scoped reservations. Loader and incubator commands use the same guarded inventory. The organizer’s STX token synchronization stays inside A07. The program awaits each command under its resource claim. A15’s exclusive queue supplies cross-run ownership.
- Read 1 must start within 300 s of the acknowledged Hettich standstill. Both samples return to their own slots. Six minutes after the earlier first read in a pair, the workflow starts preparing the quick spin. Each second read then waits against that plate’s own observed first start. The 540–660 s check also uses the returned measurement timestamp, including any connector setup delay. A14 computes each well’s OD/min from the two actual timestamps and readings.
- The result orders P1–P5, records both partners and positions, and includes every confirmed arm, loader and storage move. The makespan starts at the Hettich’s first target-update call after the form and ends at the last acknowledged slot return. Arm history uses A08’s placement timestamp. Storage/loader history uses the UTC step-return time available from their void-returning primitives.
- NIGHTSHIFT_EVENT records accompany initial inventory, resource observations, spins, reads, and transfers. After an ambiguous transfer the affected plate’s location becomes null, both endpoints lose clearance, the run becomes stale, and execution stops. Late reads and failed temperature checks cannot produce a successful RESULT.

## Offline evidence

The command fixture has a separate plate inventory, SiLA-style reader data, token store, simulated instrument travel times, and a virtual clock. It exercises the real SDK workflow/phase/step bodies, A08 guards, A07 instrument wrappers and A14 numerical reducer. It round-trips checkpoints between phases. The real clock path also passed a short elapsed-time test.

Each five-plate scenario completed ten reads, six balanced spins and 65 acknowledged plate moves. P1–P5 finished in cassette 1 levels 1–5, and CW finished on IN_1. With 18 s modeled arm placement plus 2 s retreat the virtual makespan was 2,943.4 s. With 30 s plus 2 s it was 3,135.4 s. Both are fixture timings. Another scenario injected 17.25 s of acquisition delay and verified P1’s rates against its actual 557.25 s interval. Faults covered a physically completed loader move whose answer was lost, uncertain arm/storage movements, cooling before a spin, and a read that actually started too late.

| Command from the repository root | Outcome |
| --- | --- |
| `PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=line w08-five-plates/tests` | 24 passed, including importing the official bundle and scanning all ten scopes |
| `PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=line w08-five-plates/tests tests/a07 tests/a08 tests/a14 tests/foundation` | 268 passed |
| `UV_CACHE_DIR=/tmp/a07-spin-uv uv lock --check --offline --directory w08-five-plates` | Passed |
| `UV_CACHE_DIR=/tmp/a07-spin-uv uv build --offline --wheel --directory w08-five-plates --out-dir /tmp/a07-five-wheel` | Wheel built. Local uv 0.11.16 warns its bundled backend is newer than the starter backend constraint. |
| `PYTHONPATH=/tmp/a07-five-wheel/w08_five_plates-0.1.0-py3-none-any.whl:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=line w08-five-plates/tests/test_five_plates.py` | 23 passed against the wheel |
| `RUFF_CACHE_DIR=/tmp/a07-ruff ~/.cache/uv/archive-v0/uteL6kzpQKUbIP1S/ruff-0.15.17.data/scripts/ruff check w08-five-plates/src w08-five-plates/tests` | Passed. The same command with `format --check` passed on 14 files. |
| `w01-hello-world/.venv/bin/python scripts/check.py` | Level 7 and protected checks passed. Exit 1 for absent worker .env and SUBMISSION.md. |

A01 can register and commit the reviewed paths from this worktree; the linked Git index is outside the worker’s writable roots. Platform elapsed time, operator form submission, actual connector responses and resource occupancy remain for A15 to verify on the assigned set. No credentials or platform calls were used.
