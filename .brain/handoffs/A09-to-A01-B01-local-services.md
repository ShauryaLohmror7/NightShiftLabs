# A09 local Services adapter

A01 requested this follow-up on `nightshift/A09` at `bc20d62`. The original Guardian is published at `9d6e4c8`. Review the new `nightshift/integration/`, `tests/a09/integration_services_test.py` and A09 coordination files.

## B01 wiring

Within B02's `installed_services()`, import and return the factory. Alternatively pass the result to `create_app(services=...)`.

```python
from nightshift.integration import local_mock_services

return local_mock_services()
```

The factory binds offline A03 intake, A04 planning, A05 catalog validation, A09 Guardian, A10/A11 local fault trials, and the published A13 scheduling signature when installed. Missing worker packages leave the corresponding B02 callback unset. Start and operator-response callbacks are unset. Configure B01's local-mode routing before enabling this factory on a mixed-mode server. B02's planning/evaluation callback signatures omit experiment mode, and its evaluate route currently invokes the same callback for both modes. The route has the stored experiment mode. Select these services only for `local_mock` there and keep platform validation/scheduling unavailable until backed by controller observations. The `integration.local_mock` warning carries fixture source, scope, timestamp and evidence IDs. It is never a platform approval.

The default fixture describes a known empty, extended carrier, with its one tracked plate at IN_1. It can be replaced at factory construction by a local_mock LabState with evidence IDs. The snapshot is copied. State is independent of the requested protocol. Scope comes from the explicit `device_set` argument, then the nonsecret DEVICE_SET process setting, then the synthetic sim-1 catalog. The A05 scope check remains active.

**Try in the local UI:** `Collect lot (text). Retract the empty reader carrier. RESULT keys: lot, carrier_retracted.` Create a local_mock experiment, plan it, then validate the returned version. The API persisted that version and returned `passed`. The validation predicts a legal operation on this fixture. It produces no measurements or run.

**Check an interlock:** `Read A1, H12 at 492 nm. Calculate the mean absorbance. RESULT keys: readings, mean.` With the default inventory the reader lacks a plate, yielding `failed`. With a fixture whose plate location is null, Guardian returns `blocked` with `location.required`. The same protocol passes with a separately labeled fixture locating the plate at READER. The tests exercise all three cases.

**Revisions:** B02 requires the submitted reason to exactly match the returned reason. A04 hashes its own reason into the native version ID. Revalidating the immutable parent supplies A04's repair findings. If the repairable candidate's reason differs from the request, HTTP 409 `planning.revision_reason` returns the exact native reason in `issues[0].expected`. Resubmission preserves the A04 version, parent and repair evidence. An unsupported instruction, ambiguity or unrepairable issue retains A04's actionable 422 envelope. B01 can prompt for the suggested reason or agree separate request/repair reason fields with A04. A raw SDK-style command alone is outside A03's direct action grammar in the inspected version and requests clarification.

**Stress and timing:** A11 discovers scenarios and runs A10 on explicitly requested stress tests after successful preflight. With no version-specific fault handler, injected trials report `blocked`. The fixture test also exercises a supplied handler, proving escalation on unknown outcomes and retry after an observed pre-dispatch fault. B01 can supply `record_stress_report=` to retain A11's full local event trace for B04; B02's response contains the real evidence IDs. Default standalone composition does not persist that trace. A13's candidate must be estimated and must pass Guardian revalidation. A13 had no scheduling module in this review, so B02 currently returns 503 for scheduling. A13/A01 should run the included real bounded-wait test once available, and confirm the concrete infeasibility type. The adapter handles canonical ErrorEnvelope and nonpassing ValidationResult outcomes.

## Verification

A03/A05/A09 came from this checkout. B02 `5b9a3df`, B04 `0527c17` and B03 came from Git archives. A04 planning, A10 chaos and A11 resilience were imported read-only from their active sibling worktrees. No server, controller, credentials or devices were used. Tests used FastAPI TestClient and a temporary SQLite database.

For a combined checkout the repeatable command is:

```sh
w01-hello-world/.venv/bin/python -m pytest --import-mode=importlib -q -rs tests/a09/integration_services_test.py
```

For this split-worktree review, the temporary runner prepended the A09 checkout to sys.path, appended the archived nightshift directory and the four workers' nightshift directories to nightshift.__path__, then ran pytest. Reproduce in the A09 worktree with:

```sh
mkdir -p .pytest_cache/a09-review
git archive 5b9a3df nightshift/api | tar -xf - -C .pytest_cache/a09-review
git archive 0527c17 nightshift/storage | tar -xf - -C .pytest_cache/a09-review
git archive origin/nightshift/B03 nightshift/events | tar -xf - -C .pytest_cache/a09-review
git archive bc20d62 contracts | tar -xf - -C .pytest_cache/a09-review
cat > .pytest_cache/a09-review/run.py <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import nightshift
import pytest
nightshift.__path__.append(str(Path(__file__).resolve().parent / "nightshift"))
for worker in ("A04", "A10", "A11", "A13"):
    nightshift.__path__.append(str(Path.cwd().parent / worker / "nightshift"))
raise SystemExit(pytest.main(sys.argv[1:]))
PY
PYTHONDONTWRITEBYTECODE=1 w01-hello-world/.venv/bin/python .pytest_cache/a09-review/run.py -q --color=no -rs tests/a09/integration_services_test.py
PYTHONDONTWRITEBYTECODE=1 w01-hello-world/.venv/bin/python .pytest_cache/a09-review/run.py --import-mode=importlib -q --color=no -rs tests w01-hello-world/tests .pytest_cache/a09-review/nightshift/api/tests
```

The scoped run reported **14 passed, 1 skipped**. The combined run reported **335 passed, 1 skipped**. Both skips are the same unavailable A13 live-module test. Its error boundary and candidate revalidation were tested independently. Ruff passed on the adapter and scoped tests. The protected-file diff against this checkout's HEAD was empty. A01 owns the commit and publication because the Git index and object store are outside this worker's permitted write roots.
