# A07 to A01 — Level 7 local wall-clock soak

Branch `nightshift/A07`, published workflow at `44ca414`. A single detached supervisor (PID 17886) launched pytest (PID 17891) at 12:47:23 UTC on 2026-12-01. Allow about 49 minutes plus orchestration overhead. At 12:49:54 UTC the fixture journal recorded P1 and P2 starting their balanced Hettich spin after four acknowledged transfers. This is a startup handoff. The supervisor writes the final outcome even after the launching session ends.

## Follow this run

From the A07 worktree root:

```sh
d=w08-five-plates/tests/soak-artifacts/20261201T124723Z-17881
cat "$d/status.json"
tail -f "$d/journal.jsonl"
```

The atomic status heartbeat refreshes every 15 seconds. The journal includes UTC, elapsed monotonic time, ordered move tickets, fixture placements, rotor partners and read starts. Full workflow observations are in `observations.jsonl`. A pass requires terminal `status.json` with `status=passed`, `exit_code=0`, and `verified.json`. The latter contains native Prefect run IDs/states, measured makespan, both clock measurements of each read interval, time each sample spent back in its own incubator slot, overlaps and final inventory. `result.json` contains the workflow RESULT and can exist before verification. For failure details see `pytest.log`, `supervisor.log` and the last journal entry.

## Reproduce

Run once from the repository root for each desired *new* soak:

```sh
w01-hello-world/.venv/bin/python w08-five-plates/tests/supervise_soak.py
```

The launcher creates an isolated home, SQLite Prefect database and unique evidence directory under `w08-five-plates/tests/soak-artifacts/`. It passes an allowlisted environment. The test invokes the decorated zero-argument workflow with the normal Prefect engine, an in-process ASGI API, fixture operator/hardware and real sleeps. The test blocks internet socket connects and binds as well as real SDK client construction. The launcher sets the explicit soak opt-in. Runtime artifacts stay local.

The verifier checks all five distinct plates, the barcodes, all 65 physical placements against the ordered acknowledgements, exclusive transfer resources, four temperature observations, six balanced spins and ten 96-well acquisitions. It checks read 1 against standstill, the actual 9–11 minute interval, intermediate and final slot ownership, overlapping sample read windows, all 480 well rates and the five means against the fixture data and elapsed time. The root and all 13 phase instances must complete.

## Reviewed paths and fast checks

Test fixture changes are in `w08-five-plates/tests/conftest.py`. The opt-in test, detached launcher and artifact ignore file are `soak_five_plates.py`, `supervise_soak.py` and `soak-artifacts/.gitignore` alongside it. The Prefect harness is the existing repository test dependency `tests/a06/_prefect_api.py`. Production workflow and protected paths compare clean against the published commit.

```sh
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=line w08-five-plates/tests/test_five_plates.py w08-five-plates/tests/test_five_plates_bundle.py w08-five-plates/tests/soak_five_plates.py
```

24 passed, 1 explicitly opt-in soak skipped in 1.91 s. Ruff check and format check passed on all five test files. The detached run has its own pytest process and pass criteria above. A01 can review the scoped diff. Live execution stays with A15.

Integrated regression command

```sh
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=line w08-five-plates/tests tests/a07 tests/a08 tests/a14 tests/foundation
```

290 passed in 2.32 s.
