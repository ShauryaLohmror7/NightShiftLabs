# Generated phase dispatch

Ready for lead review on `nightshift/A06` at `2621e7d`. The standard four-argument compiler now emits a completion graph. A phase can start after its dependencies and the preceding owners of its resources finish. Each phase receives the observations available at dispatch. A successful phase publishes its records and logs completion. A failed phase stops admission and the workflow drains the in-flight phases before propagating the error. Cancellation also drains through clamp cleanup.

The secure, timed shake and release chain remains one SDK phase and holds the union of its resource claims through release. Operator pauses, branches, transfers, absent claims and unrecognized resource names reserve the whole bench. Canonical instrument claims compare case-insensitively with surrounding whitespace stripped. The generated workflow retains the existing command mappings, typed conditions, dispatch guard, mandatory waits and result sources.

## Verification

Run the locked suite from the worktree root.

```sh
qa_home=$(mktemp -d)
env -i HOME="$qa_home" TMPDIR="$qa_home" PATH="/usr/bin:/bin" PREFECT_HOME="$qa_home/prefect" w01-hello-world/.venv/bin/python -m pytest -q --tb=short --color=no tests/a06
```

48 tests passed. The fixture clock recorded the short action at 0–2, its successor at 2–6 and the long action at 0–10. An explicit dependency reproducing the old cohort barrier put the same successor at 10–14. These times belong to the controlled fixture. A separate test loaded the generated file with the locked Prefect loader and ran real SDK subflows over the local in-process Prefect API. The successor signalled the still-active long phase before either could finish. Tests also cover exclusive conflicts, an unknown alias, operator isolation, failure and repeated cancellation during drain, conditional outputs and a fresh reader guard failure.

The following commands build the fresh temporary SDK fixture and check the extracted organizer bundle directly. They returned one passing test and `PASS bench-handoff/src/bench_handoff/workflow.py:compiled_flow`.

```sh
qa_home=$(mktemp -d)
env -i HOME="$qa_home" TMPDIR="$qa_home" PATH="/usr/bin:/bin" PREFECT_HOME="$qa_home/prefect" w01-hello-world/.venv/bin/python -m pytest -q --tb=short --color=no --basetemp="$qa_home/generated" tests/a06/test_dispatch.py::test_native_sdk_dispatches_successor_while_long_phase_active
env -i HOME="$qa_home" PATH="/usr/bin:/bin" w01-hello-world/.venv/bin/python -m nightshift.compiler.check_bundle "$qa_home"/generated/*0/bench-handoff
```

For another generated package, run `w01-hello-world/.venv/bin/python -m nightshift.compiler.check_bundle /path/to/generated-package`.

## Schedule integration

After passing `candidate` through Guardian, call `compile_plan(spec, plan, verdict, directory, schedule=candidate)`. The compiler preserves the completion relations Guardian uses for projected state and validates resource claims, required durations and the reservations of whole phases. An incompatible schedule returns a structured error before publishing files. Actual phase completions release reservations. Estimated offsets provide ordering information only.

The A03 → A04 → A09 → A13 → A09 → A06 reader test now passes the revalidated candidate through this interface. The v1 verdict identifies a plan version and has no schedule digest. A02 should retain the exact approved candidate in its per-run context and pass it through `nightshift.runner.pipeline` and `_gates.compile_local` when the runner needs schedule-specific ordering. Its current four-argument call already receives dependency-driven dispatch.

The scoped diff covers `nightshift/compiler/{__init__,_generate,_ordering,_dispatch}.py`, `tests/a06/{test_dispatch,test_reader_mean_pipeline}.py`, this handoff and `.brain/status/A06.json`. Git metadata is outside A06's writable roots. A01 owns review and commit.
