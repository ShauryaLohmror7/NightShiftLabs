# Repaired reader-mean schedule

Branch `nightshift/A09`, base `98cde41`. A01 can review and commit the four scoped paths listed in `.brain/status/A09.json`. B01's existing local service binding picks up this change. A01 owns the archived provider-receipt replay.

The failing HTTP case reproduced on the base commit. Guardian repaired the extended-carrier interlock, but A13 received a snapshot with only operation-keyed durations and returned HTTP 422 `schedule.duration_unknown` for `abs_read-retract-carrier`.

For local snapshots declaring `operation_duration_estimates_s`, the adapter now calls the same `nightshift.runner._gates.scheduled` function as the CLI. It maps the current revision's operations to action IDs, gives explicit action estimates priority and invokes A13. Guardian checks the resulting schedule before B02 persists it. The CLI writes its own schedule archive. The API uses B02's existing evaluation journal. The change is confined to local scheduling. Installations with only action-keyed estimates still call A13 directly.

## HTTP results

The test uses the real A02 practice protocol and state, an injected two-stage proposal, and the actual A04 repair, A09 validation, A13 scheduler and B02/B04 HTTP/storage path. Scheduling the initial version returns 422 for the interlock. Scheduling the repaired version with the original fixture returns 200. Its baseline and candidate both have these estimated intervals in seconds.

| Action | Start | End |
| --- | ---: | ---: |
| `abs_read-retract-carrier` | 0 | 2 |
| `abs_read` | 2 | 5.5 |
| `calc_mean` | 5.5 | 5.5 |

A 6.25-second action-specific override moves the read to 6.25–9.75 seconds. Missing operation estimates, invalid values, zero device duration and malformed maps return 422 and persist typed errors. Both successful schedules carry `basis=estimated`; the experiment has zero runs and the schedule evaluation has zero execution events. The two injected planning calls cover intake and the initial plan. Scheduling and repair issue no provider calls.

## Verification

Run from the A09 worktree.

```sh
w01-hello-world/.venv/bin/python -B -m pytest --import-mode=importlib --color=no -q tests/a09/integration_openai_test.py -k 'repaired_reader_mean_schedule or operation_timing_dependency'
w01-hello-world/.venv/bin/python -B -c 'import site,pytest; site.addsitedir("/Users/shaur/.cache/uv/environments-v2/nightshift-model-aa5b81f48c4e6069/lib/python3.14/site-packages"); raise SystemExit(pytest.main(["--import-mode=importlib","--color=no","-q","-rs","tests/a09","tests/a13","tests/a02/runner_integration.py","nightshift/api/tests","nightshift/storage/tests"]))'
/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check nightshift/integration/services.py tests/a09/integration_openai_test.py
git diff --check
git diff --exit-code HEAD -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py
```

The focused command passed 8 cases. Regression passed 206 tests and 34 subtests. The single skip covers the absent-scheduler configuration in a checkout with A13 installed. Ruff, whitespace and protected-file checks passed. All new timing evidence came from local fixtures.
