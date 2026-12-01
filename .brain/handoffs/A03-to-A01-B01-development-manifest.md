# Development source manifests for installed levels

A03 has the CLI and tests ready for lead integration on `nightshift/A03`, based on `1789bee`. Changed paths are `nightshift/evidence/manifest.py`, `tests/a03/test_manifest.py`, this handoff and `.brain/status/A03.json`. The core archive, registers, workflows and platform records stay under their existing owners.

## Run on the combined checkout

From its repository root, using the locked project Python, run:

```sh
python -m nightshift.evidence.manifest
```

This discovers installed packages by their `Level N` display names. Supply actual level-scoped local JUnit reports to associate cases with each snapshot. For example, on a checkout with the Level 5 test environment:

```sh
w06-manual-read/.venv/bin/python -m pytest -q w06-manual-read/tests --junitxml=/tmp/level5-local.xml
w06-manual-read/.venv/bin/python -m nightshift.evidence.manifest --junit 5=/tmp/level5-local.xml
```

Repeat `--junit N=PATH` for other reports. Pytest can produce XML even if tests fail. The CLI records that outcome. Use `--level N` to select a subset. For a subsequently released unseen request, `--protocol N=checkout/relative/path.txt` selects its exact text. The organizer's unseen briefing alone cannot serve as the default request.

## Read the artifacts

Each `evidence/development/level-N/artifacts.json` contains references named `manifest`, `spec`, `workflow` and `local_validation`. A reference has `kind`, `source`, `sha256` and `artifact`. Resolve its path **from evidence/development**, verify its bytes against `sha256`, then decode JSON. Publish `objects/`, `runs/` and the level indexes together. The append-only archive retains previous manifests. Status changes can proceed independently.

- `manifest` resolves the immutable source manifest for this index. `spec` resolves the canonical v1 ExperimentSpec from offline intake, with the original protocol text and every requirement span. Its experiment ID is `level-N`.
- `workflow` resolves the package metadata, contents digest and file inventory, phase symbols and line ranges, and a shared-package reference. Each file has its path, size, mode and SHA-256. For a committed file read `git cat-file blob <git_blob>` from the revision's repository. Unpublished UTF-8 edits are included as exact text. An unpublished lockfile or binary requires a committed Git reference. Environment files, environments and runtime caches are excluded.
- `local_validation` contains caller-associated local_mock pytest reports, each with XML SHA-256, suite timestamp/duration and per-case outcomes/timings. Failure and setup error are distinguished. Captured streams, properties and tracebacks are omitted. An empty list means no report was supplied for these inputs. Source, shared package or spec changes clear prior validations from the current index. Earlier immutable snapshots retain them.
- These records describe checked-out implementation and local fixture tests. Generated plan lowering belongs to A04. OpenAI usage, official timed-run evidence and platform observations have separate ownership and provenance.

## Observed verification

| Command | Outcome |
| --- | --- |
| `w06-manual-read/.venv/bin/python -m pytest -q tests/a03 tests/foundation` | 77 passed, including a real subprocess JUnit run exercising pass, failure, skip and setup error |
| `w06-manual-read/.venv/bin/python -m pytest -q w06-manual-read/tests --junitxml=/private/tmp/nightshift-a03-level5-junit.xml` | 8 passed |
| `w06-manual-read/.venv/bin/python -m nightshift.evidence.manifest --output /private/tmp/nightshift-a03-dev-manifest --junit 5=/private/tmp/nightshift-a03-level5-junit.xml` | Six level indexes written. All six specs matched new intake from the original protocol bytes. Phase counts for levels 1–6 were 3, 5, 5, 7, 3 and 6. Only Level 5 had supplied validation, with eight passed cases. |
| `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache nightshift/evidence/manifest.py tests/a03/test_manifest.py` | Passed |

The worker wrote smoke snapshots under the temporary directory. A01 owns the combined-checkout snapshots, publication and worker commit. Git metadata is outside this worker's writable roots.
