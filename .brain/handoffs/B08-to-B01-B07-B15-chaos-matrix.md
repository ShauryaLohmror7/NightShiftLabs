# ChaosLab handoff

B08 has review-ready files on `nightshift/B08`, based on `9b82209`. The linked Git index is outside the writable roots, so B01 owns the scoped commit. Include `web/app/chaos/`, `.brain/status/B08.json` and this handoff.

Open `/chaos?experiment=<id>&version=<id>`. The version defaults to the latest plan. Click **Test baseline**, enter the repair reason, create the revision, then click **Test revision**. The parent stays visible. Selecting an existing revision also lets the operator test its parent. Each column shows the last completed local response for that version during this visit. A reload requires another test. Visiting `/chaos` without an experiment shows the canonical fault definition with a fixture badge.

B02 supplies versions, append-only plan revision and local stress testing. The UI shows the expected safe response, the API verdict and its evidence IDs. It compares matching injections and keeps changed definitions on separate rows. A failed request preserves earlier completed reports. B02's default composition still needs the A-side planner and stress adapter. Missing services surface as API errors. B07 should honor the `action` query on `/plan?experiment=…&version=…&action=…` for direct selection of the affected action.

## Verification

Used an isolated temporary copy of B01 web commit `5a3c488`, its locked packages and the B08 files. The API check used B02 `5b9a3df`, B04 storage and local service doubles. No platform run was started.

| Working directory | Command | Outcome |
| --- | --- | --- |
| web | `node --import tsx --test app/chaos/*.test.ts` | 6 passed, covering client requests, evidence matching and rendered comparison states |
| web | `npm exec -- eslint app/chaos` | Passed |
| web | `npm run typecheck` | Passed |
| web | `npm run build` | Passed, including /chaos |
| API integration root, using the locked workflow Python | `python -m pytest -q nightshift/api/tests/test_http.py::test_all_routes_and_immutable_revisions` | 1 passed, including POST /stress-test over in-process HTTP |
| web | `npm exec -- playwright test --config app/chaos chaos.spec.ts --list` | 1 scenario discovered |
| web | `./node_modules/.bin/playwright test app/chaos/chaos.spec.ts --retries=0 --reporter=line` | Browser blocked before the test body. macOS denied the Chromium Mach port. Loopback bind also returned EPERM. |
| web | `npm run lint` | Exit 1 in the pinned snapshot, React effect rule in app/studio/page.tsx:11, plus two config warnings |

B15 can run `npm run dev` and `npm exec -- playwright test --config app/chaos chaos.spec.ts` from web on a browser-capable host. This test mocks the API and checks the actual controls. After backend composition, repeat the interaction with the bound local adapter to collect its evidence.
