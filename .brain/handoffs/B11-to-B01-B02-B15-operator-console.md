# Operator console for lead review

Branch `nightshift/B11`, base `d7f5332`. Review the new files under `web/app/operator/`, this handoff, and `.brain/status/B11.json`. The linked Git index and refs are outside the worker's writable roots. B01 can commit the scoped changes after review on the worker branch.

## Integration

- Open `/operator?run=<id>` to load a v1 snapshot through B01's `api.run`. B02 supplies the current prompt, JSON Schema and form ID. Polling updates the prompt and terminal state. A read failure disables submission until a successful refresh.
- The renderer supports named scalar fields, numeric bounds, integer fields, Boolean answers, enum dropdowns, local enum references and SDK confirmation. Prompts and form descriptions are displayed as text. Unsupported controls show a controller-review message. The backend owns conditional prompts, weighing decisions, retry limits and run termination.
- A local mock response uses `api.respond` with a fresh idempotency key. A repeat gesture during submission sends one request. After an uncertain receipt, the retry uses the same key and payload. Replay and platform snapshots are read-only under the current B02 controller contract.
- Holding a response disables submission locally and shows the run and form IDs for handoff. The operator contacts the controller directly. The console reports a stopped run only from a backend snapshot. B01 can link the route from the run view, and B15 can exercise it with B02's local mock handler.
- With no run ID, `/operator` offers two standalone practice forms using the public weighing and manual-read protocols. Practice submissions validate in memory. An invalid or unavailable run ID never falls back to a fixture.

## Verification

Run the following from the repository root. The DOM suite uses React, the production browser client, mocked same-origin HTTP responses and an isolated jsdom 26.1.0 installation. This worktree used a cached copy exposed under `/private/tmp/nightshift-b11-dom/node_modules`. To reproduce in another checkout, install jsdom 26.1.0 in a temporary directory and set `NODE_PATH` to its node_modules directory.

| Command | Outcome |
| --- | --- |
| `cd web && NODE_PATH=/private/tmp/nightshift-b11-dom/node_modules node --require tsx/cjs --test app/operator/tests/console.test.mjs app/operator/tests/schema.test.ts` | 11 passed. Covers the Level 2 weighing, all five Level 5 pauses, invalid answers, unknown command outcome, focus after hold and return, duplicate submit, uncertain receipt, stale read, stopped state and read-only sources. |
| `cd web && node --require tsx/cjs --test src/client/*.test.ts` | 20 passed. The package's default `npm --prefix web test` hit sandbox EPERM creating the tsx CLI IPC pipe. The direct Node invocation ran the same files. |
| `cd web && ./node_modules/.bin/eslint app/operator --max-warnings 0` | Passed. |
| `npm --prefix web run typecheck` | Passed. |
| `npm --prefix web run build` | Passed. Next listed the dynamic operator route. |
| `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` | Passed. |
| `npm --prefix web run lint` | Exit 1 at the existing studio/page.tsx line 11. Two existing config warnings. B06/B05 own those paths. |
| `npm --prefix web run dev -- --port 3211` | Sandbox denied the loopback listener with EPERM. |
| `cd web && node --test app/operator/tests/keyboard.browser.mjs` | Chromium startup denied by the macOS sandbox at bootstrap_check_in. The keyboard-only browser flow still needs B15 verification with the local web server on port 3211. |

Zero platform executions. The DOM tests verified native form constraints, attached labels and focus transfer during intervention. Actual Tab, Enter and arrow-key behavior requires the browser run above.
