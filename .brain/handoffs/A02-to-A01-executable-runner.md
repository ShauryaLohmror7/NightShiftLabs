# A02 executable local runner

Branch `nightshift/A02`, base `95e0855`. Review `nightshift/runner/`, `tests/a02/practice/`, `tests/a02/runner_integration.py`, `tests/a02/with_runner_dependencies.py`, this handoff and `.brain/status/A02.json`. The shared Git metadata is outside the worker’s writable roots. A01 owns the commit and integration.

## Integration

`nightshift.runner.run_protocol` and `python -m nightshift.runner` take a UTF-8 protocol, v1 local LabState, explicit catalog set, empty or new output package directory and archive root. The CLI returns absolute paths, slug, immutable revisions, stage and error details, and execution receipt and report. Exit codes are 0 for passed, 1 for failed or unverified and 2 for blocked. See `nightshift/runner/README.md` for import and CLI examples. The runner is synchronous and can be called in a backend worker thread.

The default path uses A03/A04 directly. Pass a model name and injected `create_response` to run A05’s Responses composition with the event extractor and planner. Remote model use requires explicit opt-in. A04 repairs the immutable plan from A09’s issues. The same orchestration runs distinct A10 rehearsals and final local executions, A11 scenarios with A12 evidence-bound recovery, A13 scheduling with A09 revalidation, A06 local package generation and SDK import checks, then A14 scientific verification. The final checks for a single reader mean independently compare observed wells and settings with source intent. The archive stores original inputs, specs, revision history, fault events and decisions, estimates, generated code and hashes, final observations, verdict and actual accounting. Missing usage stays null.

Each invocation has its own in-memory B04 execution store. A01’s persistent ArtifactArchive retains evidence under the preparation ID. Estimated durations come from the supplied fixture. A10 currently blocks anchored execution without an observed clock. When this occurs the runner preserves the block, records the independent A13/A09 timing review and omits compilation and dispatch. A06's local compiler supports a reviewed reader binding. Additional device bindings depend on their module owners. A15 remains the only future platform dispatch path and requires a separately approved platform package and exact version. All validation here was device-free.

## Reproduction

Run in the A02 worktree. The helper loads reviewed role packages including A13 and the shared SDK steps from `513f6ae`, plus B04 storage from `0527c17`. It needs those local Git objects and the locked workflow environment. It creates a private temporary import tree.

```sh
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest -q --color=no \
  tests/a02/test_runtime.py tests/a02/runner_integration.py tests/foundation w01-hello-world/tests
```

83 passed. Thirteen runner cases cover the deterministic and injected model paths, original wells versus changed wells, a second plain-language protocol, bounded repair, recovery, timing blocks, stale state, missing estimates, missing model accounting, compiler directory preservation and CLI output.

A06’s supplementary decorated-flow tests ran against a temporary in-process Prefect API. All three passed, including a changed observation at dispatch.

```sh
qa=$(mktemp -d /private/tmp/a02-sdk-gate.XXXXXX)
git archive 513f6ae tests/a06 pytest.ini | tar -xf - -C "$qa"
PREFECT_HOME="$qa/prefect" PREFECT_SERVER_ANALYTICS_ENABLED=false \
  w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest \
  -q --color=no -p no:cacheprovider "$qa/tests/a06/test_reader_mean_pipeline.py"
```

The older supplementary tests at `83cc345` failed because their fixture omitted A13's required duration estimates. The lead's published test revision supplies these estimates. The runner's own fixture supplied them throughout.

```sh
work=$(mktemp -d /private/tmp/nightshift-a02-practice.XXXXXX)
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py cli \
  tests/a02/practice/reader-mean.txt --state tests/a02/practice/reader-state.json --device-set sim-1 \
  --output-dir "$work/reader-practice" --archive-root "$work/evidence" \
  --experiment-id reader-mean-practice > "$work/result.json"
```

Exit 0. Guardian rejected the initial extended carrier. After one repair the final local execution observed A2 = 0.0002 and H11 = 0.0095. A14 verified the mean 0.00485. The temporary example output is `/private/tmp/nightshift-a02-practice.093pOP/reader-practice`, with the JSON receipt at `/private/tmp/nightshift-a02-practice.093pOP/result.json` and the archive at `/private/tmp/nightshift-a02-practice.093pOP/evidence`. Preparation ID `8655034c-a5cc-43b6-854d-1c3618e1366e`. Execution ID `1ab28397-f175-4a80-8637-4d84d70037b5`.

```sh
ruff_bin=/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff
"$ruff_bin" check --no-cache nightshift/runner tests/a02/runner_integration.py tests/a02/with_runner_dependencies.py
"$ruff_bin" format --check --no-cache nightshift/runner tests/a02/runner_integration.py tests/a02/with_runner_dependencies.py
git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py
```

Lint and formatting passed. Protected-file comparison returned an empty diff. Next, A01 can commit the listed paths and run the CLI directly once B04 storage is present in the combined checkout.
