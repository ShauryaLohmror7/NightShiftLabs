# B06 published protocol intake

Ready for B01 review on `nightshift/B06` at base `6df28cb`. The complete local review patch is `/private/tmp/nightshift-B06-protocols-iixa2el8/B06.patch`. The worker’s linked Git index and refs are outside its writable roots. B01 can review and commit the paths listed in `.brain/status/B06.json`.

Studio lists titles from the published catalog. Choosing a level loads its verbatim source through B01’s typed transport. Scientists can edit it, upload a custom file, or return to their prior free-text draft. Failed imports retain the previous draft and offer retry. Tab saves preserve the source of edited copies and reopen older plain-text drafts.

Creation carries the optional level query only for the selected, unedited published source. The review’s New protocol link opens `/studio?new=1`. B01 owns persistent workspace navigation. The experiment creation payload and planning endpoints follow the existing contract.

## Verification

Run the following from `web/` with the locked dependencies and Node 22.22.3. The Python interpreter supplies FastAPI TestClient and SQLite test dependencies. HTTP tests use a temporary database and fixture extraction and planning adapters. The seven imported protocol bodies and titles were checked against `challenges/`.

| Command | Outcome |
| --- | --- |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.. STUDIO_PYTHON=/Users/jivitheshanagani/.codex/worktrees/nightshift-platform/NightShiftLabs/w01-hello-world/.venv/bin/python node --test app/studio/studio.test.mjs` | 16 passed, 0 skipped; local HTTP and SQLite with fixture extraction and planning |
| `npm test` | 23 client tests passed |
| `npm run lint` | passed |
| `./node_modules/.bin/eslint app/studio --max-warnings=0` | passed |
| `NEXT_TELEMETRY_DISABLED=1 npm run typecheck` | passed |
| `NEXT_TELEMETRY_DISABLED=1 npm run build` | passed; /studio prerendered |

From the repository root, `git diff --check` and `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` both exited 0. Platform runs: 0.
