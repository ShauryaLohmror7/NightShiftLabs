# A13 scheduler handoff

The implementation on `nightshift/A13` uses the frozen v1 foundation at `4e945c6`. A01 can review and commit the paths listed in `.brain/status/A13.json`. Git metadata and fetch refs are outside the worker’s writable roots.

## Caller bindings

- A02 and B02 can call `nightshift.scheduling.schedule(plan, state)`. It returns a canonical `Schedule` or `ErrorEnvelope`. Each issue identifies the failed constraint and, where available, the action. Pass a candidate to A09 for revalidation.
- A04 supplies the concrete execution path, its dependencies, resource claims, bounds and actions. Each spin is one shared action for the two loaded plates. The scheduler retains the actions and their identities. An unresolved branch or repeat returns `schedule.conditional`.
- Supply full elapsed-time estimates keyed by action ID in `state.resource_states["duration_estimates_s"]`. This is a proposed v1 metadata convention for the local fixture or controller. The estimates cover the whole operation, including operator handling, travel and return to standstill. A timed wait and a timed shaker command can use their specified seconds. An untimed compute action is a zero-duration milestone by default. Missing mechanical and operator estimates produce a structured unknown. A vote from the scheduler does not clear A09’s pre-dispatch guards.
- For transfers, use `action.expected_effects.plate_move` with `plate`, `from` and `to` and claim the mover and relevant resources. Output intervals retain the plan’s exact claims. The search also reserves the plate, both endpoints and associated devices internally. A08 supplies observed locations, `workcell.empty_locations` and a quiescent `workcell.claims`. For spins, supply A09’s `balanced_pairs` or current positive `plate_masses_g` with an ordered `balance.check` and its source-bound tolerance. Both opposing rotor positions must be occupied.
- Relative deadlines constrain starts. A start anchor can permit overlap. An explicit dependency still requires predecessor completion. The greedy search tries the opposite resource order if the first order violates a bound or occupancy. It has a finite search budget. `schedule.search_limit` means the search was inconclusive. The scheduler makes no optimality claim.
- `schedule.baseline` holds a feasible sequential ordering of the same actions, estimates and windows. An empty baseline means a comparison is unavailable. B12 should suppress savings for an empty baseline.

## Checkpoint and makespan

`replan(plan, state, events)` returns the same v1 result types. Pass a complete, contiguous, chronological single-run history from sequence 1, the immutable plan version, and a matching current observation. Per-action timing needs `action.started` and `action.completed`, or A08’s matched `workcell.transfer.started` and `workcell.transfer.completed`. The latter retains its original reservation ID and plate. A final B03 `lab_state.observed` carries the snapshot directly. A08’s enriched transfer completion or resource observation can carry it in `payload.state`. A controller with only run logs still needs authoritative action boundaries.

Offsets use the first observed action start. Completed intervals stay fixed, and the next possible start is the snapshot timestamp. A measured duration can raise a subsequent estimate for the same device operation, resources, parameters and transfer. Configuration-dependent Hettich starts use their own elapsed estimates. Partial actions, unknown outcomes, active claims, divergent plate locations and missed windows return issues. This facade computes a proposed remainder. A15 owns execution decisions, and A09 owns dispatch checks.

`makespans(schedule, action_ids=...)` returns predicted, measured and predicted sequential seconds for the selected action span. Mixed observed and future intervals retain estimated basis. Measured makespan requires observations covering every plan action. Retain the run source alongside these figures. For the official five-plate result select the first device command through the final placement, excluding barcode intake. A14/A15 own the official time and result evidence.

## Offline verification

| Command | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a13` | 35 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q --color=no -p no:cacheprovider tests w01-hello-world/tests` | 65 passed on the A13 foundation checkout |
| `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache nightshift/scheduling tests/a13` | Passed |
| `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` | Exit 0 |

The 82-action five-plate fixture used two sample pairs and one sample/counterweight pair. Every second read began 540–660 s after its plate’s first read. All five plates and the counterweight returned to their starting positions. With fixture durations the candidate spanned 1,894 s and its valid sequential comparator spanned 2,230 s. Measured makespan was null. The kinetic fixture checked five starts relative to the first read, concurrent warm/mix reservations and the interleaved incubator and quick-spin transfers.

This command passed with the lead checkout mounted for read-only imports. The smoke checks A09’s verdict on an actual scheduler candidate and replans from transfer receipts emitted by A08’s Workcell.

```sh
w01-hello-world/.venv/bin/python -B -c 'import nightshift, runpy, shared; nightshift.__path__.append("/Users/shaur/NightShiftLabs-a01/nightshift"); shared.__path__.insert(0, "/Users/shaur/NightShiftLabs-a01/shared/src/shared"); runpy.run_path("tests/a13/integration_smoke.py", run_name="__main__")'
```

After integration the equivalent is `PYTHONPATH=. w01-hello-world/.venv/bin/python tests/a13/integration_smoke.py`. The optional CP-SAT backend was omitted. OR-Tools is absent from the locked worker environment. The separate Level 7 package in A01’s later known-level handoff is pending as a follow-on deliverable.
