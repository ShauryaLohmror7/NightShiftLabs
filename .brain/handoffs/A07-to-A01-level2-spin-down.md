# Level 2 handoff to A01

Branch `nightshift/A07`, base `bc20d62`. Review `w03-spin-down/`, this handoff and `.brain/status/A07.json`. Git metadata is outside the worker's writable roots. A01 owns the commit and the workspace-list entry.

The official package display name is `Level 2` and the entrypoint is `workflow.py:spin_down_flow`. Its five SDK phases mix the developed plate, obtain up to three weighings, load/spin/unload the Hettich, read/return the plate, and handle abnormal teardown. The read uses A14's WELLS and plate_mean and all physical calls use A07's assigned-device steps.

- The first weighing collects the barcode and both masses. Repeat forms ask for the two new masses. Decimal comparison accepts a 2 g difference in either direction. A third failed weighing ends with the prescribed stop RESULT while both plates are with the operator at the balance.
- The sample goes in rotor position 1 and the counterweight in 2. The operator confirms each transfer before the door closes. The BioShake uses 5 s acceleration, a supported value selected because the protocol specifies only duration and speed.
- The retry decision uses SDK 0.23 ExecutionError and the structured SiLA error identifier in its parsed or raw data. One MaxCyclesPassedError refusal permits one acknowledgement and one restart. The result uses the settings returned by the completed spin and the OD values returned by the reader.
- Other device errors stop the run and request operator reconciliation. After an uncertain spin the door stays closed, the workflow issues no further movement, and the operator must verify standstill and secure the instruments. The original error propagates after confirmation. The failure path emits no scientific RESULT. The tests inject SDK-parsed connector errors and OutcomeUnknownError locally.

## Verification from the worker root

| Command | Outcome |
| --- | --- |
| `PYTHONPATH=w03-spin-down/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no w03-spin-down/tests` | 18 passed, including console dispatch, official bundle import and all ten device-set scans |
| `PYTHONPATH=w03-spin-down/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no w03-spin-down/tests tests/a07 tests/a14 tests/foundation` | 181 passed |
| `UV_CACHE_DIR=/tmp/a07-spin-uv uv lock --check --offline --directory w03-spin-down` | Passed |
| `UV_CACHE_DIR=/tmp/a07-spin-uv uv build --offline --wheel --directory w03-spin-down --out-dir /tmp/a07-spin-wheel` | Built the wheel. The installed uv 0.11.16 warns that its native backend is newer than the starter backend constraint. |
| `PYTHONPATH=/tmp/a07-spin-wheel/w03_spin_down-0.1.0-py3-none-any.whl:shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no w03-spin-down/tests/test_spin_down.py` | 17 passed against the built wheel |
| `RUFF_CACHE_DIR=/tmp/a07-ruff ~/.cache/uv/archive-v0/uteL6kzpQKUbIP1S/ruff-0.15.17.data/scripts/ruff check w03-spin-down/src w03-spin-down/tests` | Passed. The same command with `format --check` passed on 10 files. |
| `w01-hello-world/.venv/bin/python scripts/check.py` | Level 2 and protected-file checks passed. Exit 1 for the worker's absent .env and SUBMISSION.md. |

Tests exercised the SDK workflow, phase and step bodies with local service and operator fixtures. This sandbox denies loopback server binds, so Prefect server submission was outside the local verification. No platform access occurred. After review A01 can add the package to the workspace list. The authorized controller owns deployment and assigned-device validation, including the Hettich configuration response.
