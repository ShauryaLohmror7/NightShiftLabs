# Scientific calculations and evidence report

Branch `nightshift/A14`, foundation `4e945c6`. A01 already integrated the first wash slice at `70fb27e`. Review the remaining A14 working-tree files listed in `.brain/status/A14.json` and take the updated science exports together with curve.py and kinetics.py. Git metadata is outside this worker’s writable roots.

## Compiler and controller

Use `shared.library.science` in the workflow bundle. Inputs are operator answers, A07’s well-to-OD mapping and, for kinetics, A07’s timed read records. The package uses the standard library.

- `wash_result(barcode, readings, threshold, wavelength_nm)` returns the official wash object. `plate_mean(readings, wells)` supports a protocol-selected subset.
- Construct a `PlateMap` from explicit wells or use `PlateMap.from_columns` with the protocol’s standard concentrations, adjacent sample column pairs and ordered sample names. Empty wells remain in the raw acquisition. The full official map and sample order are exercised in `tests/a14/test_curve.py`.
- `read_difference_pct(a, b, layout)` returns the mean relative difference on all standard wells, in percent. Pass the operator's A/B answer to `standard_curve_result(barcode, a, b, layout, protocol=..., agreement_limit_pct=..., cv_limit_pct=..., read_choice=...)` only when required. A zero sample mean yields null CV. With a zero denominator in the read comparison, the protocol supplies no read-selection rule. Catch `UndefinedReadAgreement` and retain its `observed` payload with both raw reads and the null statistic for review.
- `kinetic_rates(reads, expected_count=..., start_windows_s=...)` consumes one plate's ordered actual read starts in UTC and well mappings. It returns `rates` and `mean_rate` in OD/min. Optional inclusive windows are seconds since read 1, one interval per later read. Include the acquired timestamps and actual instrument/movement metadata when assembling the protocol RESULT.

## Backend and report integration

Use `nightshift.verification.verify_result` with the v1 spec, plan, reported result, terminal run status, source and persisted events. Supply reviewed requirement checks keyed by immutable requirement ID and a reducer of the observed events. A check receives only events from actions assigned to that requirement and returns a `RequirementFinding` with its verdict and the IDs it used. For each trace entry, resolve its source quote on the spec and its action and actual payload on the referenced events. The returned v1 ExperimentResult retains the official reported payload and the requirement-to-event links. For conditional outputs, pass all source-declared key lists as `output_variants`; the reducer reconstructs the active branch from observations.

The supplied `wash_from_events` reducer takes explicit barcode and read `Observation(action_id, kind)` selectors. Supply observed barcode payload `{barcode}` and read payload `{wavelength_nm, readings}`. Bind these to persisted event names in the backend. The test kinds are fixture labels. Other protocols can compose the same verification interface with the numerical primitives and observed metadata. Missing checks or observations yield unverified. A completed wash exceeding its limit yields failed even when the reported result is exactly right.

## Local fixture results

| Inputs | Observed result |
| --- | --- |
| 95 wells at 0.005 OD, H12 at 0.101 OD | Mean 0.006, only H12 above threshold, passed false |
| Two standards in duplicate at 10 and 20 ng/mL, corrected OD pairs (1, 3) and (3, 5) | Slope 0.2, intercept 0, R² 0.5. Sample wells at corrected OD 3 and 3 give 15 ng/mL and CV 0% |
| Duplicate sample concentrations 0 and 10 ng/mL | Mean 5 ng/mL, CV approximately 141.42%, flags below and cv |
| Two reads at 0 and 9.125 min, A1 OD 0.500 and 0.135 | A1 rate −0.04 OD/min. The other 95 constant wells yield mean rate −0.04/96 OD/min |

`w01-hello-world/.venv/bin/python -m pytest -q tests/a14` passed 36 tests. `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` passed 66 tests, including the protected-file checks. Fixture measurements only. Platform verification depends on A15 and persisted observations from B02/B03.
