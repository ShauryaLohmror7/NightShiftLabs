# B13 scientific report handoff

Branch `nightshift/B13`, base `d7f5332`. Review the ten files under `web/app/reports/`, this handoff and `.brain/status/B13.json`. B01 owns integration and commit. The worker's linked Git index is outside the writable roots.

## Route and dependencies

- `/reports?run=<id>` reads B02's stored v1 report through B01's typed client. `/reports` loads the explicitly labelled carrier-check fixture. The committed fixture is stopped and contains no measurements.
- The report shows execution, scientific verification, assay flags, and missing evidence separately. The heatmap is a row/column table with the exact source values. Kinetics uses actual read times and supports plate/well selection. The standard curve uses the supplied fit across the reported sample range. V1 provides no explicit calibration-point pairs or per-requirement verdicts. The UI displays only the available fit, source quotes, planned actions, event IDs, timestamps and payloads. JSON download preserves the validated report envelope.
- B04 storage, B02 HTTP and A14 wash output were exercised in-process. The local 96-well fixture produced mean OD 0.006, H12 above threshold and a failed assay in a completed, unverified run. Curve and kinetic rendering use organizer-shaped test payloads. Controller measurements and browser interactions remain for integration testing.

## Verification

From the repository root, the following commands passed.

```sh
set -e
b13_backend=$(mktemp -d /private/tmp/nightshift-B13.XXXXXXXX)
git archive 5a3c488 nightshift contracts/v1 shared/src/shared/library/science | tar -x -C "$b13_backend"
cd web
PYTHON="../../../NightShiftLabs/w01-hello-world/.venv/bin/python" PYTHONPATH="$b13_backend:$b13_backend/shared/src" node --import tsx --test src/client/*.test.ts app/reports/*.test.tsx app/reports/tests/wash.integration.tsx
npm run typecheck
./node_modules/.bin/eslint app/reports
npm run build
```

All 28 tests passed (20 client, seven report, one A14/B04/B02 integration). The build lists the dynamic `/reports` route. In an integrated checkout, use its existing Python test environment and set `PYTHONPATH="$PWD/..:$PWD/../shared/src"` from `web/`. The `node --import tsx` command runs the tests without the CLI listener that caused `npm test` to exit with `listen EPERM` here.

Repository-wide `npm run lint` in `web/` exited 1 on the existing Studio `react-hooks/set-state-in-effect` error, with two config warnings. `npm run start -- --port 31313` exited 1 because the sandbox denied the loopback bind. B15 should exercise the route, selectors, anchors and download in the integrated browser smoke. B01 can commit the scoped diff after review. No platform execution or network fetch was performed.
