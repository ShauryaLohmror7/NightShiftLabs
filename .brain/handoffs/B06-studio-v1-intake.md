# B06 Protocol Studio handoff

The implementation is ready for lead review in the `nightshift/B06` worktree, based on `9b82209`. Tests used an isolated export of B01 integration commit `e71806c` with the B06 Studio directory overlaid. The linked Git index and refs are outside the worker's writable roots. B01 can commit the paths listed in the status file. A unified review patch is available on this machine at `/private/tmp/nightshift-B06.IjQqXklu/B06-review.patch`.

## Behavior and integration

- Paste text, import a UTF-8 Markdown or text file, or restore a saved tab draft. The editor preserves the source and rejects blank text, null characters and input above the shared 64 KiB limit.
- The example panel renders the bundled canonical specimen immediately and refreshes it through B01's fixture client. Failed fixture reads retain the labelled specimen. Submission always uses the scientist's editor content and `local_mock` mode.
- Submission opens `/studio?experiment=<id>`. Requirements, quantities, requested keys and clarification questions come from the returned specification. B02 may persist the specification during planning, including before a planner failure. The view reads it back.
- Plan retry checks version history for an already-saved response. The review link targets B07 at `/plan?experiment=<id>&version=<version>`. B07 supplies that destination. A02/A03 supply runtime planning and extraction through B02. The Studio performs intake and planning only.
- The component integration case exercises B02's actual ASGI routes and B04 SQLite through FastAPI TestClient with the canonical specimen as the local extractor/planner. It checks persistence by reopening the experiment. No device or execution call is part of the test.

## Verification

The commands below ran from `/private/tmp/nightshift-B06.IjQqXklu/integration/web` on Node 22.22.3. The web dependencies are from the committed B05 lock. The test runner also resolved JSDOM 26.1.0 from the isolated parent directory. B05 should add `jsdom@26.1.0` as a dev dependency if this suite is adopted into the standard web gate. From an integrated checkout with JSDOM available, set `PYTHONPATH` to the repo root and `STUDIO_PYTHON` to the test environment's Python interpreter for the ninth case.

```sh
export PATH="$HOME/.nvm/versions/node/v22.22.3/bin:$PATH"
PYTHONPATH=/private/tmp/nightshift-B06.IjQqXklu/integration STUDIO_PYTHON=/Users/jivitheshanagani/.codex/worktrees/nightshift-platform/NightShiftLabs/w01-hello-world/.venv/bin/python node --test app/studio/studio.test.mjs
node --import tsx --test src/client/*.test.ts
NEXT_TELEMETRY_DISABLED=1 npm run typecheck
npm run lint
./node_modules/.bin/eslint app/studio --max-warnings=0
NEXT_TELEMETRY_DISABLED=1 npm run build
```

All nine Studio cases and twenty client tests passed. Typecheck passed. Lint passed with two warnings in the existing PostCSS and Tailwind configs. Studio lint passed with zero warnings. The production build prerendered `/studio` and exited 0. Next reported multiple lockfiles in the temporary directory hierarchy. The `npm test` wrapper could not open the tsx CLI's IPC socket in the sandbox. The direct Node command above ran the same twenty client tests.

The isolated dispatch-base typecheck initially reported shared-client errors at `wire.ts:15` and `transport.test.ts:17`. The updated B01 client and B05 lock resolve them on the verified integration snapshot.

From the B06 root, `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` and `git diff --check` exited 0.
