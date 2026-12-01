# A02 orchestration handoff

The implementation and acceptance tests are ready for review in the A02 worktree on `nightshift/A02`, based on `4e945c6`. The v1 contract and ownership files match the inspected lead revision `2c09591`. The shared Git index, object store and refs are outside the worker’s writable roots. A01 can review and commit the files in `.brain/status/A02.json`.

## Backend bindings

Import `orchestrate`, `Services`, `Limits`, `QueueController` and `observe_run` from `nightshift.orchestration`. Pass the original text, experiment ID, a preparation run ID, a run-scoped compiler output directory, the assigned catalog and the initial LabState. `Services` takes the published A03 extract_spec, A04 build_plan, A09 validate, A13 schedule and A06 compile_plan callables directly. `check(spec, plan, schedule, artifact)` verifies the compiled artifact and returns a version-bound ValidationResult. Give each run its own output directory.

Local mock and chaos callbacks receive (spec, plan, capabilities, state). The chaos callback accepts the v1 stress-test response as a decoded dictionary, including each FaultScenario, outcome and evidence IDs. An adapter may also return a ValidationResult. A10 supplies local operations and seeded faults. The stress evaluator owns the verdict. Run the same selected trials against each revision. A14 verification receives (spec, plan, batch), with terminal status and all original evidence events. Bind verify_result with the reported payload, reviewed checks, reducer and conditional output variants for the protocol.

A recoverable plan rejection sends the previous version and structured issues to A04. Optional scheduler and compiler repair callbacks receive the owning error. Without a repair callback, the run returns BLOCKED with the owner, stage, issues and remediation. Limits default to three candidate plans, three repairs and 120 seconds. Configure max_tokens with a nondecreasing per-run usage meter. Model adapters can read current_budget() to set request timeouts and token allowances. Synchronous adapters must enforce their own in-flight limits.

## Checkpoints and execution

Supply an atomic checkpoint sink from the backend. It receives detached v1-compatible JSON snapshots of the spec, revisions, rejection evidence, schedule, gate verdict, control events, execution key, receipt and observed events. Persist before streaming. Pre-plan checkpoints carry the stage directly because wire events require a version. The preparation run and A15 execution receipt own separate event sequences. Keep A15’s original IDs, timestamps and sources for verification.

On the authenticated server, bind QueueController(queue, actor, authorize) as the platform controller. The pure authorization callback checks the actor and exact reviewed request before enqueue. A15’s durable approved-version lookup and exclusive worker own deployment and physical execution. The adapter only calls enqueue, get and events. Local mode uses the separate local_executor binding.

When the returned checkpoint is at OBSERVE, inspect execution_status. For a queued, running, controller-blocked or operator-paused execution, poll observe_run(snapshot, services=..., checkpoint=...) after the controller advances. Serialize polls per run. It reads events after the stored cursor and verifies terminal evidence without submitting another job. Handle forms and reconciliation through A15/B02. If submission raises after a possible mutation, use the saved execution key to reconcile against the controller queue. A storage exception stops progression. The backend owns persistence, authorization for reads and crash recovery.

For individual B02 endpoints, bind the same component functions with the experiment's frozen spec, current catalog and state. A backend execution request referencing an existing approved version should use that stored version and A15's queue. The full orchestrate entry point starts a new preparation run.

## Evidence

| Command from the A02 root | Result |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q tests/a02` | 40 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` | 70 passed, including the 40 A02 tests and protected-byte checks |
| `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache --output-format concise nightshift/orchestration tests/a02` | All checks passed |
| `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` | Empty diff |

The additional offline integration test passed against the committed A03/A05/A09/A10/A14/A15 modules. Guardian rejected a missing result declaration and accepted the repair and its schedule. A10 injected a lost observation and the local caller recorded its escalation. A15 persisted a local queue receipt and evidence in a temporary SQLite database. The test withdrew the queued job before start, resumed observation, and A14 reported stopped/unverified. Platform command count was zero. In an integrated checkout, run `w01-hello-world/.venv/bin/python -m pytest -q tests/a02/published_facades.py`.

To reproduce the one-test integration gate on the isolated foundation, run the following in zsh.

```sh
fixture_root=$(mktemp -d /private/tmp/nightshift-a02-facades.XXXXXX)
git archive 2c09591 nightshift/{capabilities,chaos,controller,guardian,intake,verification} shared/src/shared/library/science | tar -xf - -C "$fixture_root"
w01-hello-world/.venv/bin/python - "$fixture_root" <<'PY'
import nightshift, pytest, shared.library, sys
from pathlib import Path
overlay = Path(sys.argv[1])
nightshift.__path__.append(str(overlay / "nightshift"))
shared.library.__path__.append(str(overlay / "shared/src/shared/library"))
raise SystemExit(pytest.main(["-q", "tests/a02/published_facades.py"]))
PY
```

A04, A06 and A13 used fixtures with the frozen call signatures. A01 should rerun the integration path with their published implementations. B02/B04 own the durable checkpoint and transport bindings. Live execution remains with A15.
