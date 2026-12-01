# Integration queue

| Order | Work | Admission evidence |
| --- | --- | --- |
| 0 | A01 contracts and fixtures, B01 generated client and transport | Frozen SHA, Python and JSON Schema round-trip, B01 acknowledges checkout and TS fixture checks |
| 1 | A15 Hello World and Level 1, A07 reader/shaker, A14 wash math | Local mocks, official local SDK and operator forms, serialized platform queue after team setup |
| 2 | A03/A05 → A04/A08 → A09; A10/A12 → A11 | Source mapping, capability references, unknown-state rejection and repeated identical fault exercise |
| 3 | A13/A06 → A02; B04/B03 → B02 → frontend | Schedule revalidation, action mapping, bounded repair, observed events, reconnect and mock E2E |
| 4 | B14/B15 delivery, advanced levels where time permits | Actual platform evidence, fresh-clone verification and organizer handover |

A01 and B01 use private issue 1 for integration turns and immutable handoff SHAs. Workers use nightshift/<ID> in isolated worktrees. Dry-run from the clean integration checkout, then queue 14 with at most six running after both leads sync. Start A15, A07, A14, A05, A09 and A03 first. Use the launcher only once per ID. The default launcher initializes worktrees without .env. Keep operator secrets only in the designated controller checkout.

Every 5–10 minutes inspect git worktree list, worker git status/logs and per-agent status. At each 15–25 minute integration cycle fetch origin, compare the pinned worker commit to its base, inspect all paths and tests, then merge onto the clean integration branch in dependency order. A01/B01 take turns pushing integration. Preserve worker changes when providing updated bases. A nonzero worker exit or a passing process with unreviewed output stays pending.

Use scripts/nightshift-verify.sh for the foundation and available Python suites. It installs from the existing event workflow lock. Use scripts/nightshift-verify.sh integration after B05 publishes web dependencies and npm ci has run in web. Use scripts/nightshift-verify.sh submission in the controller checkout for the full gate. Run each workflow's own pytest suite and B15's E2E separately when added. Preserve any nonzero official-check result with its exact outstanding items. A01 baseline has four: team name, device set, level workflow and submission handover. B15 fills SUBMISSION.md with actual evidence.
