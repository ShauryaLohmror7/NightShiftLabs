# Delivery and pitch handover

## Reproduce the local checks

Use a fresh clone of the reviewed integration commit, Node 22.13 or later, and uv. Start from the repository root. The full mock flow uses B02/B03/B04 and the Studio, Plan, ChaosLab, Operator console and Scientific report routes. The smaller smoke suite also runs on the original B01 fixture foundation.

```sh
scripts/nightshift-delivery.sh setup
scripts/nightshift-delivery.sh build
scripts/nightshift-delivery.sh smoke
scripts/nightshift-delivery.sh mock
(cd web && node --import tsx --test e2e/export.test.ts)
w01-hello-world/.venv/bin/python -m pytest -q web/e2e/test_mock_api.py
```

Playwright starts and closes its own production web server on 127.0.0.1:3215 and its local API on 127.0.0.1:8215. Leave those ports free. The fixture API serves committed examples. The full mock API stores each suite's runs in a temporary SQLite database and injects a carrier-occupancy scenario. The tests submit an uploaded protocol, inspect a blocked validation, request a revision, exercise the same scenario, answer the mock operator form, check the stopped report and resume the event stream at the applied sequence. The browser uses Studio, Plan, ChaosLab, Operator console, Scientific report and the Evidence desk. It checks the downloaded report against the same-origin API response. The assertion on the report expects an unverified outcome. These tests require no event credentials.

For a rehearsal, run `scripts/nightshift-delivery.sh api` and `scripts/nightshift-delivery.sh web` in separate terminals after building. Open `http://127.0.0.1:3215/demo`. Stop each process with Ctrl-C after the rehearsal.

## Pitch assets

| Source | Generate and show |
|---|---|
| Local mock | Run `scripts/nightshift-delivery.sh export-mock /tmp/nightshift-mock-pitch` with a new output directory. Open its `index.html` offline, or load its `events.jsonl` in the Evidence desk. The single canonical event records a synthetic stale connection. A successful browser run also writes `local-mock-chaos.png` and `local-mock-replay.png` under `web/test-results/`. Copy the wanted images before another run. |
| Published platform capture | Use `scripts/nightshift-delivery.sh pitch-capture 1 d19de0a1-61d6-464c-b971-2e20c19fba30 /tmp/nightshift-level-1.html` on the integrated checkout. Open the HTML directly for the completed wash check, recorded operator prompts, reader data and result comparison. It preserves sparse sequence numbers from the reviewed A15 timeline. |
| Canonical event recording | A15 provides a reviewed v1 JSONL recording and its SDK run ID from the team’s platform receipts. Run `scripts/nightshift-delivery.sh export-platform /path/to/cleared-events.jsonl /tmp/nightshift-platform-pitch SDK_RUN_ID`. Show the resulting offline page or import its JSONL. Match the SDK ID, team and terminal status to A15’s receipt before presenting it as an actual team run. |
| Timed benchmark | B14 reconciles the selected timed session and usage. Use only its observed attempts, time and token counts. Store the required transcript and usage in the official timed-run directory. |

The exporter checks the v1 schema, a single run, contiguous sequences, unique event IDs and the declared source. The platform path checks the SDK run ID in A15 controller events or B03 mapped logs. It copies public event identifiers and times, recognized status and finite numeric wells from cleared reader measurements or result records. It drops free text, operator answers, labels and unrelated payloads. Review identifiers and generated assets before sharing. The offline page loads from disk without scripts, a server, the platform or a network. Keep the controller’s original evidence private for reconciliation.

For the two-minute pitch, open the mock screenshot of the baseline and revision first. Explain the missing observation and the operator guard. Then show the actual platform recording, a cleared prompt from the controller transcript and the corresponding observed measurement or result. State the scientific verdict supplied by the verifier. If the controller evidence is pending, show the labelled local recording and name the missing gate. Reserve the following minute for questions. At pitch time the organizers control the devices.

## Official ZIP checklist for the lead and controller

- [ ] Confirm the team and device set against the controller assignment, and fill the agent model, tool and exact startup instructions. For each attempted level include the workflow slug, a completed team platform run ID and the selected timed run from the receipts. Leave the other rows empty.
- [ ] Include agent code, prompts and instructions and one `wNN-*` workflow folder per attempted level with display name `Level N`. Confirm the snapshot has the team tag, assigned device set, default execution on that set, and a valid device-derived `RESULT` for the completed run.
- [ ] For each selected timed session include `timed-runs/level-N/usage.json` and `timed-runs/level-N/transcript.*`. Cross-check IDs, UTC times, event key owner and token rows with B14's receipt audit. Inspect the transcript for credentials before committing. The official fresh timed clone excludes generated level workflows and starts a new conversation with the event key. Level 8 uses the exact released request between 15:15 and 16:00.
- [ ] In the controller checkout run `uv run scripts/check.py` and review each finding. Compare protected files/sections to the published `event-v1` tag byte for byte. Confirm the full browser gate on the target integration revision and inspect the separate platform evidence.
- [ ] Review the files staged for submission. Check the names and contents of the full committed tree that will be archived, including transcripts, screenshots and nested archives. Exclude credentials, private receipts, developer logs and local fixture exports from the evidence package. The public starter `.env.example` belongs in the repository. Confirm `.env` and any other private env files are absent.
- [ ] Commit the reviewed submission, then run `git archive --format=zip -o "<TEAM_NAME>.zip" HEAD`. Replace the placeholder with the exact team name. Run `unzip -t "<TEAM_NAME>.zip"` and `unzip -Z1 "<TEAM_NAME>.zip"`, inspect the manifest and verify the submitted SHA and evidence against the tables.
- [ ] Upload the named ZIP to the organizers’ Submissions Drive folder before **16:15 Berlin time**. The latest upload with that name before the deadline counts. From 16:15 leave deployments, runs and arm teaching to the organizers. The pitch starts at 16:30.

Use the organizer's [judging and handover rules](../../JUDGING.md), [submission template](../../SUBMISSION.template.md) and B14's [timed-run receipt procedure](../../tests/platform/README.md).
