# B14 benchmark handoff

The QA runbook and commands live in `tests/platform/README.md`. B14's changes are in the `nightshift/B14` worktree. The Git index lives outside this worker's write permission. B01 can review and commit the paths listed in `.brain/status/B14.json`.

- **A15** owns the serialized official queue. Use a new private receipt directory for each timed conversation. Capture every organizer start receipt, terminal status, completed run logs, team binding and first-request UTC evidence. Preserve the exact reviewed transcript and generated usage file. The runbook gives capture and reconciliation commands. Official attempt and token evidence is pending.
- **B02** can run the local practice probe once intake, planning and validation are wired. The frozen foundation returns HTTP 404 on `POST /api/experiments`. The mock-transport tests exercise the independent oracle. The practice uses a bench plate asset tag and an empty reader carrier.
- **B15** owns the browser flow, controller preflight and final package. Collect `timed-runs/level-N/usage.json` and `timed-runs/level-N/transcript.*` for the chosen timed run. Cross-check IDs against the submission table. Keep fixture evidence outside the handover.
