# Official protocol planning for B01, A09 and A01

Branch `nightshift/A04` at base `172199b`. The diff is ready for lead commit. Code and tests live under `nightshift/planning/` and `tests/a04/`.

## Calling the planner

```python
from pathlib import Path
from nightshift.capabilities import catalog
from nightshift.intake import extract_spec
from nightshift.planning import build_plan, plan_checkpoint, reviewed_plan_verdict

text = Path("challenges/level-1-wash-check.md").read_text(encoding="utf-8")
spec = extract_spec("a04-source-review", text)
plan = build_plan(spec, catalog("sim-2"))
checkpoint = plan_checkpoint(spec, plan)
verdict = reviewed_plan_verdict(spec, plan)
```

B01's existing local planning callback already calls `build_plan`. Persist its wire plan unchanged. B01 can display `checkpoint["origin"]`, the installed package name, and the per-call label, source references, argument expressions and enclosing control flow. `reviewed_manifest(spec)` returns the source manifest independently of the experiment ID. The `root=` keyword on the checkpoint, manifest and verdict functions selects a trusted local checkout for inspection. Keep it in server configuration.

A09 can return `reviewed_plan_verdict(spec, plan)` whenever the return value is present, ahead of scheduling, compilation or execution. A genuine installed package reference returns `blocked` with `planning.source_review_only`. Altered source or a mismatched native plan ID also blocks. A dynamic candidate delegates to normal Guardian validation. Awaited calls, branches, RESULT log locations and loops in an installed package describe source. An iteration count, actual transfer, measurement or elapsed duration needs separate run evidence. Each wire review action depends on package verification. Runtime order stays in the cited workflow.

Exact protocol text selects a pinned source package. Changes to the text go through general planning and may require clarification. A missing package or changed package archive returns `planning.reviewed_package`. The archive digest covers the workflow Python source, pyproject and lock. Shared implementations, device observations and operator answers require separate review. An intentionally changed package needs a reviewed pin update. A persisted old version remains independently inspectable in storage.

For unrelated protocols, the generated action graph supports operator-directed transfers with explicit plate identity, rectangular or enumerated wells, absorbance at a catalog-validated wavelength, and a mean bound to a specific read. Markdown sections and list items retain their source requirements. An Output keys section accepts field names or a flat JSON object with null placeholders. Unsupported sections, comments, example values and output fields without a producer require clarification.

## Actual offline checkpoint

The checked sample is [wash-check.source-review.json](../../tests/a04/fixtures/wash-check.source-review.json). Its plan ID is `p1-5589d7737f7ebad651167c85a6a024d43f8771e387b83fb1535f55ab4a2c7b4f-3c7021ef4e68fd1fe5fe327598fde0337d0cd82c610e7a53d9b15cb518ca8cb1`.

| Level 1 object | Canonical archive SHA-256 |
| --- | --- |
| Workflow package | `c4b73dda130560db02c7e2dd596b6b01487c95e5392fa50728ab7a9d691e7e32` |
| Inspected source manifest | `c42900a87782a27538a261009dcd6e6f0c2d4e9c0c6f74e7e6af02afc36800cb` |
| Sample checkpoint including the plan version | `da997a7742b03dcc018fe90a2ba00677b4c0ad94e594eaa12428916cd8f7016a` |

The read phase is called at `w02-wash-check/src/w02_wash_check/workflow.py:17`. The phase definition is at `w02-wash-check/src/w02_wash_check/phase_02_read.py:16`. The file digest is `69d4144c38ea5357ff0c5d7381deee785bca6bcd71e9f8c3c76b1b036139d404`. The entrypoint logs RESULT at `w02-wash-check/src/w02_wash_check/workflow.py:19`. The sample test archives the package, manifest and checkpoint in a temporary ArtifactArchive and verifies the returned object hashes on readback. Canonical hashes use compact sorted UTF-8 JSON. The fixture uses indentation for reading.

## Verification

The A04 worktree contains five level packages. The all-seven test used the installed packages in A01's local integration checkout, including A07's Level 7 commit `ce285ab`, and the B01/B02 HTTP API and B04 storage in the crosscheck checkout. The HTTP test used FastAPI TestClient with a temporary SQLite file. All seven plans returned 201, round-tripped through the versions endpoint and received a nonpassing validation verdict. No external service was contacted.

```sh
A04_TEST_PACKAGE_ROOT=/Users/shaur/NightShiftLabs-a01 w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.append("/Users/shaur/NightShiftLabs-crosscheck/nightshift"); raise SystemExit(pytest.main(["--import-mode=importlib", "-q", "-rs", "--color=no", "tests/a04"]))'
# 69 passed
w01-hello-world/.venv/bin/python -m pytest --import-mode=importlib -q --tb=line --color=no tests w01-hello-world/tests
# 652 passed, 19 skipped on the split A04 checkout
/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache nightshift/planning tests/a04
# All checks passed
git diff --check
# Exit 0
```

A01 owns integration and the shared Git metadata is outside A04's writable roots. B01 owns checkpoint rendering. A09 owns binding the dedicated review verdict. The existing Guardian already declines these manifests in all seven cases. On a combined checkout, run `w01-hello-world/.venv/bin/python -m pytest --import-mode=importlib -q -rs tests/a04` directly.
