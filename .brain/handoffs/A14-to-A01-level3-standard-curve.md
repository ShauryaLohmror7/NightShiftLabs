# Level 3 standard curve ready for lead review

Branch `nightshift/A14` with base `bc20d62`. Changed paths are `w04-standard-curve/`, this handoff and `.brain/status/A14.json`. A01 owns workspace registration and integration.

The zero-argument entrypoint uses the assigned BioShake and Infinite reader via the integrated guarded steps. It mixes at 600 rpm for 60 s, using the event example’s 5 s acceleration. After read A returns, it leaves the plate in the retracted reader and awaits a real 120 s before a second independent full-plate read. Both timestamps come from A07 at the measurement call. The plate returns to the bench and the empty carrier retracts before analysis or an operator read choice.

The workflow uses A14’s `PlateMap` and `standard_curve_result`. For the strict branch it calls the underlying exact shared `_read_difference` function because the public percent display can round a value just above 5% down to 5.0. The typed `read` form accepts A or B. At or below the threshold every well uses the mean. Undefined agreement records null with both raw measurements preserved and stops. A failed measurement requires confirmation of reader standstill and clearance before unloading. Unconfirmed handoffs leave the carrier stationary.

In addition to the single protocol RESULT, operator and reader evidence is logged under `OPERATOR_BARCODE`, `CURVE_MIX`, `CURVE_READ` (label, plate, wavelength, UTC start and 96 ODs), `CURVE_WAIT` (measured monotonic elapsed seconds), `CURVE_AGREEMENT` and, on disagreement, `OPERATOR_READ_CHOICE`. These CURVE records are available in workflow logs. A15/B03 can map their prefixes if structured event ingestion is needed.

| Local command | Outcome |
| --- | --- |
| `PYTHONPATH=w04-standard-curve/src w01-hello-world/.venv/bin/python -m pytest -q w04-standard-curve/tests` | 13 passed |
| `PYTHONPATH=w04-standard-curve/src w01-hello-world/.venv/bin/python -m pytest -q w04-standard-curve/tests tests/a14 tests/a07 tests/foundation` | 176 passed |
| `UV_CACHE_DIR=/private/tmp/nightshift-a14-uv uv lock --offline --check --directory w04-standard-curve` | Exit 0, 143 packages |
| `w01-hello-world/.venv/bin/python -c 'from scripts import check; check.check_protected(); check.check_workflows(); raise SystemExit(bool(check.problems))'` | All selected organizer checks passed |

Local fixtures exercised the CLI entrypoint, SDK-decorated function bodies, real connector argument/response handling and reducers. The mocked measurement took 2 s and the mocked clock recorded an additional 120 s before read B. The independent duplicate sample fixture gave 30 ng/mL with choice A, 50 ng/mL with B and 40.25 ng/mL using the mean at exactly 5% disagreement. The sandbox denies loopback server binding, so a Prefect server-backed run remains for the controller. Git metadata is outside the worker’s writable roots. Changes are in the working tree for A01.
