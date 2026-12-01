# A04 planner handoff for A01, A02, A06, A09 and A13

Ready for A01 review on `nightshift/A04` at foundation `4e945c6`. The locally visible integration commit `bc20d62` retains the same v1 contract and A04 ownership. The worker index and object store live outside the writable worktree. A01 owns the commit and integration.

## Calling the planner

- `nightshift.planning.build_plan(spec, capabilities, *, previous=None, issues=())` accepts A03's ExperimentSpec and A05's scoped catalog. It generates review candidates from composed prose instructions and exact catalog commands. Unrecognized clauses and unresolved intake return a `PlanningError` with a canonical `.envelope` and source reference.
- `plan_from_actions(spec, capabilities, actions)` checks proposals in the canonical v1 Action format. It preserves independent graph roots, typed branches, bounded repeats, resource claims, predicted effects, operator forms and time windows. A03's original source and result keys stay attached through requirement IDs. Guardian owns scientific coverage across execution paths.
- For free text beyond the deterministic grammar, `event_planner(create_response=..., model=..., record_usage=...)` returns a callable with the frozen planner signature. The host supplies the authorized client, request deadline, retry policy and usage recorder. The adapter records each response before inspecting its status, accepts action proposals or clarification questions, and validates proposals locally. A04 tested this path with fake responses only.
- Revisions accept scoped ValidationIssue objects. A quantity correction uses the original bound value and unit. A known extended carrier before a read can add a retract action under the same branch guard. Unknown physical state requires reconciliation. Each successful revision records its parent, reason, changed action IDs and issue source references. A02 owns iteration budgets. Storage must supply the original immutable spec for imported opaque v1 parent IDs.

## Bindings and integration limits

Device actions use the pair of A05's device type in `resources` and qualified command in `operation`. Parameters use literal catalog names. A prose mix expands to secure, timed shake and release. An omitted acceleration uses the 5 s example in DEVICES.md, subject to catalog validation. A prose read presumes a loaded plate. An explicit manual plate transfer records `plate_move` and claims the operator and involved instrument resources.

Operator forms use `operator.input` and explicit transfers use `operator.confirm`. Waits use `wait` and `duration_s`. Observed field references in `result.project` and `science.wash_result` require direct dependencies. The standalone `plate_mean` reduction is a planning candidate pending an A06 template. A06 also blocks anchored windows pending a runtime timing guard. A09 and A13 should check the original bounds when reviewing schedules.

`expected_effects.output_keys` names requested result fields. `outputs_schema` declares output types for conditions. `quantity_bindings` maps requirement IDs to literal parameter names. Reader results use `readings` and `wavelength_nm`. Carrier commands can expose `carrier_retracted` on confirmed completion. Expected effects represent predictions.

## Local verification

| Command from the A04 root | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a04` | 42 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests w01-hello-world/tests` | 72 passed, including protected-byte checks |
| `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache nightshift/planning tests/a04` | Passed |
| `w01-hello-world/.venv/bin/python -B -c 'import nightshift, runpy; nightshift.__path__.extend(f"../{owner}/nightshift" for owner in ("A03", "A05", "A06", "A09")); runpy.run_path("tests/a04/integration_smoke.py", run_name="__main__")'` | Exit 0 using the neighboring offline implementations |

In the integration smoke, Guardian rejected a read with the carrier extended. The revision added a retract action and Guardian passed it with a dispatch-time recheck. The current A06 compiler returned `unbound_runtime_guard` for that physical workflow. A separate form-and-wait plan compiled with both actions mapped. A06/A15 own the dispatch-time adapter. After integrating the four dependencies, run the smoke with `PYTHONPATH=. w01-hello-world/.venv/bin/python tests/a04/integration_smoke.py`. The smoke checks the current compiler gate and needs updating when that adapter ships.
