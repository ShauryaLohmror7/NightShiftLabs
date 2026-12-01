# Independent scientific verification for platform captures

Branch `nightshift/A14` at base `d54cc1c`. Review `nightshift/verification/` and `tests/a14/`. The A14 Level 1 handoff includes the offline invocation. A01 owns the actual captures, archive root and publication.

## Applying the verifier

- `verify_capture(capture)` returns a detailed audit with recomputed values, the capture SHA-256, A15 controller sequences, stable replay IDs where available, and passed/failed/unverified checks.
- `verify_platform_capture(capture)` returns a canonical `ExperimentResult` for the enriched terminal A15 export. Its run ID is the controller job ID. Use the separate platform_run_id for the platform link. The report uses observed event IDs independent of RESULT and terminal status. The facade cross-checks the timeline against A15's replay before using those IDs. Older timeline-only exports can be audited and archived; A15 needs an enriched export to bind a canonical report.
- `record_capture_verification(capture, ArtifactArchive(root))` computes the verdict and archives the exact capture plus detailed report in one content-addressed record (`scientific.verification`). An unchanged retry immediately after recording the same snapshot returns the existing receipt. A changed snapshot appends another record. The original export and prior records remain intact.
- A01 can produce both the archive entry and the JSON for A15 with one command: `w01-hello-world/.venv/bin/python -m nightshift.verification "$capture" --archive "$archive" --experiment-result > "$report"`. Supply the canonical report to A15's offline exporter for **the same frozen snapshot**. On a refreshed snapshot rerun the verifier. Compare the archived audit's capture SHA-256 with the A15 binding's capture_sha256. Older timeline-only files use the same command without `--experiment-result`. The CLI also supports a read-only audit without `--archive`.

## Coverage

| Level | Independently checked | Evidence limitations |
| --- | --- | --- |
| 1 | Barcode, measured 492 nm, all 96 ODs, mean, strict threshold, flagged wells, assay flag and exact RESULT keys | Missing acquisitions, wavelength or barcode leave the result unverified. A native SiLA observation preserves well order when zipping IDs and absorbances. A helper observation and a wash log must agree. |
| 2 | Accepted paired weighings, inclusive 2 g limit, three-weighing stop payload, measured plate and OD mean | A normal spin's actual settings are absent in current operation events. |
| 3 | Both actual reads ordered by acquisition starts, 16-standard agreement, accepted A/B selection or mean, blank correction, fit and 30 sample statistics | Missing actual times, choice when required or raw measurements leave dependent fields unverified. |
| 4 | Observed robot moves, measured full plate, mean and barcode | Loader bucket history lacks independent plate-associated timestamps. |
| 5 | Accepted operator fields, read mode and correct well subset, mean, spill, lid-stop branch, final carrier observation when available | Exact workflow pause/resume and carrier-return timestamps cannot be recovered from controller receipt times. |
| 6 | Five read starts, timing windows, raw wells, per-well least-squares slopes and mean rate, observed robot moves | Independent temperatures, complete history and command settings are still required for the full RESULT. |
| 7 | Five barcodes and paired reads, actual-time slopes/means and 9–11 minute windows. Group reads by observed plate ID or a time interval bounded by that plate's observed placement on and removal from the reader. | Ambiguous plate associations, spin settings and independent makespan endpoints keep the affected claims unverified. |

The scope is correctness of the official RESULT against recorded observations. A wash that correctly reports an above-limit well now has verification `passed` and independently computed `assay_passed=false`. This supersedes the earlier A14 handoff's use of the verification field for assay cleanliness. Capture-level checks still report numerical mismatches even when other measurements are missing.

## Acceptance

- `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a14/test_capture.py` — 22 passed.
- `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a14 tests/foundation` — 93 passed.
- A separate offline call to the published A15 `bind_verification` at `20ac779d` accepted the canonical synthetic fixture report. Its capture SHA-256 matched the independently computed digest. This check called the pure binding function only.
- Changing raw H12 from 0.101 to 0.005 with the 95 other wells at 0.005 changed the recomputed mean from 0.006 to 0.005. The unchanged RESULT failed comparisons for readings, mean, above_threshold and passed. The archive test retrieved both immutable versions.

Only fixture data was used. A01 must apply this release to genuine captures. The worker's Git metadata is outside writable roots, so changes remain in the worktree.
