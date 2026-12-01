# Level 5 manual read

A03 has a reviewable package at `w06-manual-read/` on `nightshift/A03`, based on `bc20d62`. The package contains its SDK workflow, three phases, console entrypoint, project lock and local tests. A01 registers the workspace folder when merging.

The workflow uses the integrated team-scoped reader steps and the science library's `WELLS` and `plate_mean`. It reads 96 or 48 wells at 492 nm. It timestamps each pause and answer in UTC, and records each carrier movement immediately after the awaited shared step returns. The shared confirmation form preserves an explicit negative load answer. Measurements and operator answers supply the RESULT data.

The initial form counts toward the three lid checks. A third negative lid answer leaves the reader in its official retracted start state and produces the specified lid-stop RESULT. Unload and cleaning each have a three-prompt cap. Any reported spill remains latched until the cleaning branch runs. If plate removal or cleaning is still unconfirmed, the protocol supplies no completion payload. The workflow fails with a manual-recovery instruction and leaves the carrier extended. Successful responses and carrier returns are also logged individually.

| Command from the worktree root | Observed outcome |
| --- | --- |
| `UV_CACHE_DIR=/private/tmp/nightshift-a03-uv uv lock --offline --check --directory w06-manual-read` | Passed |
| `UV_CACHE_DIR=/private/tmp/nightshift-a03-uv uv sync --offline --frozen --extra test --directory w06-manual-read` | Installed the locked package and test environment |
| `UV_CACHE_DIR=/private/tmp/nightshift-a03-uv uv run --offline --frozen --extra test --directory w06-manual-read python -m pytest -q -c ../pytest.ini tests` | 8 passed |
| `w06-manual-read/.venv/bin/python -m pytest -q w06-manual-read/tests tests/a03 tests/a07 tests/a14 tests/foundation` | 209 passed |
| `UV_CACHE_DIR=/private/tmp/nightshift-a03-uv uv run --offline scripts/check.py` | Exit 1. Level 5 and protected-file checks passed. Worker checkout lacks .env and SUBMISSION.md. |

Tests exercised the CLI main, SDK workflow/phase/step bodies, shared operator wrapper, reader adapter and science function. They mocked the reader service, device inventory and pause responses, and bypassed Prefect server submission. This worker cannot bind a local server socket. Platform execution remains with the designated controller.

The worker can edit the scoped files but the shared Git metadata is outside its writable roots. A01 can review and commit the workflow folder, this handoff and the A03 status, then register the folder.
