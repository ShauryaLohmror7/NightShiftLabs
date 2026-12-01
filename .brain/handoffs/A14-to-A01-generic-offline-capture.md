# A01 handoff — generic offline Level 8 reports

On `nightshift/A14` at base `910c028`, call `verify_capture(capture, expected_platform_run_id=remote_id)` on A15's trusted public export. The optional ID pins the export to the caller's known platform run. A15 owns source authentication. The verifier checks the public receipt, timeline, replay identities, RESULT index and original JSON where available. Its SHA-256 binds the report to the exact input snapshot.

Level 8 returns `scope="capture_integrity"`, the observed workflow status and the public `reported_result` (null when absent). Check entries cite sparse timeline sequences and matching replay event IDs when supplied. A retained original, a projection with the original withheld, an absent RESULT and competing RESULT logs have distinct findings. A malformed or mismatched export raises `ValueError`. Every accepted generic report has `scientific_verdict="unverified"`, `assay_passed=null` and an empty `recomputed` object.

Running captures have no `experiment_result`. A terminal replay yields the usual `ExperimentResult` with its observed execution outcome and an empty scientific requirement map. For a future independently reviewed protocol calculation, the existing `verify_result(spec, plan, ..., checks=..., recompute=...)` interface accepts run-bound evidence and a trusted reducer. Generic capture checks alone establish no scientific outcome.

CLI equivalent: `w01-hello-world/.venv/bin/python -m nightshift.verification "$capture_file" --expected-platform-run-id "$remote_id"`. Add `--experiment-result` for terminal replay or `--archive "$archive_dir"` to retain the capture and report together.

From the worktree root, the focused gate passed 59 tests and the complete A14 gate passed 164. All eight published Level 1–7 capture reports also matched the base revision's complete JSON reports.

```sh
env -i HOME="$(mktemp -d)" PATH=/opt/homebrew/bin:/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false PYTHONPATH="$PWD" w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=short tests/a14/test_generic_capture.py
env -i HOME="$(mktemp -d)" PATH=/opt/homebrew/bin:/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false PYTHONPATH="$PWD" w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=short tests/a14
```

Review the scoped diff in `nightshift/verification/{capture,_capture_inputs,_generic_capture,__main__}.py`, `tests/a14/test_generic_capture.py` and this handoff. The worktree's shared Git metadata is outside the writable roots, so A01 owns the commit.
