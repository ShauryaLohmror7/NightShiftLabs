# B07 workflow plan review

Branch `nightshift/B07`, worker base `9b82209`. B01 can review and commit `web/app/plan/`, `.brain/status/B07.json` and this handoff. The linked Git index and refs are outside the worker’s writable roots.

## Routes and data

- Open `/plan` for the local carrier example. The canonical v1 validation blocks retraction because occupancy is unknown. The illustrative v2 adds an operator question and guards retraction on the answer. It carries the parent evidence reference and has no validation verdict. Both versions are local fixtures. The page bundles the canonical example for offline use and refreshes it through the fixture API.
- Link from Studio or ChaosLab to `/plan?experiment=<id>&version=<version>&action=<action_id>`. Experiment mode comes from the experiment record. Missing versions, stale parents and service errors are visible. An experiment request failure never substitutes the carrier example.
- The version timeline drives the React Flow graph, keyboard-operable action list, selected action, validation and parent diff. Conditions, timing anchors and bounded repeats use wire action references. Selecting a finding focuses the affected action. Validation runs on request and its result is scoped to the specific version.
- Request revision sends the current head and the entered reason through B01’s client. A successful response selects the new child. v1 exposes no direct action-edit or approval operation. A02 planning and validation callbacks must be bound on B02 for those requests to succeed. The route makes no run, controller or device calls.

## Verification

A temporary checkout of B01 integration snapshot `5a3c488` used the locked B05 web stack with the B07 route overlaid. From its `web/` directory:

| Command | Outcome |
| --- | --- |
| `node --import tsx --test app/plan/tests/review.test.tsx src/client/*.test.ts` | 29 passed, including 9 B07 tests |
| `./node_modules/.bin/eslint app/plan` | Passed |
| `npm run typecheck` | Passed |
| `npm run build` | Passed, including static /plan |
| `npm run lint` | Existing studio/page.tsx:11 set-state-in-effect error and two config warnings |
| `./node_modules/.bin/playwright test --config app/plan/tests review-browser.spec.ts --list` | Two cases discovered |
| `./node_modules/.bin/playwright test app/plan/tests/review-browser.spec.ts --workers=1 --reporter=line` | Blocked before assertions. Chromium Mach registration denied. A separate local listener probe returned EPERM. |

From the integration snapshot root, `/Users/jivitheshanagani/.codex/worktrees/nightshift-platform/NightShiftLabs/w01-hello-world/.venv/bin/python -m pytest -q nightshift/api/tests/test_http.py::test_all_routes_and_immutable_revisions` passed (1 test, in-process B02/B04 HTTP and SQLite with local service doubles). From the B07 root, `git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py` returned 0.

B15 should start the integrated web app on 127.0.0.1:3000 in a browser-capable workspace, then run `./node_modules/.bin/playwright test --config app/plan/tests review-browser.spec.ts` from web/. Those cases intercept the same-origin API locally. B01 can include the route test command in the web gate. B06 owns the studio lint finding.
