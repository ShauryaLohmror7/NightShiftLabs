# B12 scheduler handoff

Branch `nightshift/B12` starts at `d7f5332`. Review `web/app/schedule/`, `.brain/status/B12.json` and this handoff. The review patch is `/private/tmp/nightshift-B12.NzIq2G/B12-review.patch`. Git metadata is outside the worker’s writable roots. B01 owns commit and integration.

## Route and evidence

- `/schedule` renders the bundled canonical carrier fixture immediately. Refresh uses the shared fixture API. Both example schedules finish at 1 s and the page reports the same estimated finish time.
- `/schedule?experiment=<id>&version=<revision>` reads the experiment, matching plan and schedule through B01’s typed GET client. Omitting the revision selects the latest published plan. Errors preserve the API message and available rule/remediation details. Refresh retries the selection.
- The common-axis Gantt, exact interval table and resource selector use the same records. The view highlights same-alternative overlaps on shared resources. Adjacent intervals and zero-duration milestones do not occupy the same interval. Allowed start windows resolve from the specified start or end of the anchor in each alternative. Missing or repeated anchors are marked unresolved.
- The finish comparison uses the latest end offset from the common origin, including initial idle time. Unequal action counts, missing required work, unresolved windows and visible conflicts suppress the difference. Comparison reports the direction and magnitude for the supplied basis. A v1 Schedule has one basis for both alternatives. A simultaneous measured-versus-forecast overlay would require separate identified series upstream.
- B02 and A13 still need to bind the runtime scheduling service in the tested integration snapshot. The local integration test uses real B02 routes and B04 SQLite, with a fixture schedule callback. A separate transport test exercises an observed schedule under platform mode. Platform runs: zero.

## Verification

The integrated web directory was `/private/tmp/nightshift-B12.NzIq2G/web`, an export of B01 commit `e932dd7` with the B12 schedule folder overlaid. Node v22.22.3. Commands ran from that web directory.

```sh
npm ci --offline --no-audit --no-fund
npm run lint
npm run typecheck
npm run build
npm test
PYTHONPATH=.. SCHEDULE_PYTHON=/Users/jivitheshanagani/.codex/worktrees/nightshift-platform/NightShiftLabs/w01-hello-world/.venv/bin/python node --import tsx --test app/schedule/schedule.test.tsx app/schedule/schedule.integration.test.mjs
```

Clean install, lint, typecheck and production build passed. The build lists the dynamic schedule route. All 23 shared client tests and 9 scheduler tests passed. For a different integrated checkout, use its test Python interpreter with FastAPI, httpx and the v1 contract dependencies. JSDOM comes from the integrated B05 lock. This test runs B02 in process.

On the dispatch worktree, `cd web && ./node_modules/.bin/eslint app/schedule`, `npm run typecheck`, `npm run build`, and the eight standalone scheduler tests passed. Full `npm run lint` on that older base flags the existing Studio effect at `web/app/studio/page.tsx:11` and two config warnings. The integrated snapshot passes full lint. `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` passed. A browser-server smoke test was unavailable because loopback binding returned EPERM.

B01 can take the review patch after checking its paths and add the scheduler test commands to the integrated gate. B02/A13 can then smoke-test a persisted experiment against the installed scheduler.
