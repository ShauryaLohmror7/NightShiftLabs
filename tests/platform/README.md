# Benchmark QA

Run commands from the repository root. B14 covers offline regression and evidence checks. B02 supplies the local runtime, B15 owns browser E2E and submission, and A15 owns the single platform queue. Fixtures belong in temporary test directories. Only evidence from the selected official conversation belongs in `timed-runs/`.

## Test matrix

| Gate | Owner and entry point | Evidence to retain |
| --- | --- | --- |
| Unit and contract | Component owner suites, including Foundation, Guardian, science, scheduler, compiler and Chaos. Run `scripts/nightshift-verify.sh` after each merge batch. | Commit, exact command and exit status. Inspect failures for coverage, bounds, unsafe retries, missing observations and incorrect scientific outputs. A skip leaves that case unverified. |
| Platform regression | B14. Run `uv run --frozen --project w01-hello-world --extra test python -m pytest -q tests/platform`. | Fixture API responses, independent practice oracle and its negative cases, disposable fresh-clone tests, organizer usage exporter and receipt reconciliation tests. |
| Independent local integration | B02/B14. Against B02's loopback local-mock backend run `PYTHONPATH=. uv run --frozen --project w01-hello-world python tests/platform/practice_request.py`. | The practice request asks for an operator-entered asset tag and two ordered movements of an empty reader carrier while an inert plate stays on the bench. Check source text, result key, typed form, requirement links, plan order, version and Guardian verdict. This probe ends at validation. A missing route, unsupported request or blocked validation leaves generalization unverified. |
| UI and mock E2E | B15. Run `scripts/nightshift-delivery.sh build` then `scripts/nightshift-delivery.sh mock` on the integrated checkout. Playwright starts the test API and web server on loopback. | Browser trace through input → rejection → revision → local fault test → operator answer → report. Exercise reconnect and check event source, run ID and measured inputs in the report. Record a blocker if the suite or service is unavailable. |
| Platform smoke and public protocols | A15 serializes Hello World, then each team's level run. Use the organizer deploy and run scripts. | Actual team tag and device set, completed run ID, terminal state, raw `RESULT` JSON, operator answers and observed device actions. Check each published procedure, branch, timing window and result from this run's measurements. Keep development, timed and scored run IDs distinct. |
| Timed-run evidence and handover | A15 captures receipts. B14 reconciles. B15 runs `scripts/nightshift-verify.sh submission` in the controller checkout. | Selected ID in `SUBMISSION.md`, reviewed transcript, organizer-format usage, all observed starts, UTC completion time and official check output. Organizers establish final attempt counts and scores. |

Resolve a gate using the evidence listed for that row. Passing an offline fixture or the organizer's static check establishes only the checks actually exercised.

## Fresh-clone preparation

Before the first model request, select the reviewed system SHA and create a **new destination** from the published starter. Use a separate destination for each timed session.

```sh
python3 tests/platform/prepare_clone.py "$SYSTEM_SHA" "$NEW_CLONE"
git -C "$NEW_CLONE" diff --cached --stat
git -C "$NEW_CLONE" diff --cached --check
```

The helper checks the published `event-v1` tag against the team's baseline and stages the committed system delta. It includes `nightshift`, `shared`, `contracts`, `scripts`, `web`, `tests` and three foundation documents. The starter supplies normal workflow instructions, public protocols and `w01-hello-world`. Review the manifest and contents for the system actually used, including any team instructions or tools outside these paths. Give the agent its normal instructions. Keep prior level workflows, previous session material and credentials out of the system overlay. An offline rehearsal may use `--starter-url` with a trusted local Git mirror at the same tag.

Start a fresh conversation in that checkout using the event OpenAI key exclusively for this timed session. Give the exact protocol. Only the agent writes code from this point. A human may handle operator actions. Capture the first model request's UTC dispatch time when available. Level 8 uses the exact released request at 15:15 Berlin and ends by 16:00. At 16:15 the organizers take the deployment snapshot and use the workcell for scoring.

## Capture one official session

A15 binds a fresh, private receipt directory to the selected conversation, team's display name, device set and level slug. Keep these notes and receipts outside the submission tree. In the controller checkout use the following commands at their corresponding points in the run. The controller handles credentials locally.

```sh
set -o pipefail
mkdir -p "$RECEIPTS/statuses"
uv run scripts/deploy.py "$SLUG"
uv run scripts/run.py start "$SLUG" | tee -a "$RECEIPTS/starts.log"
uv run scripts/run.py follow "$RUN_ID"
```

Use the ID printed by each start. On exit 3, answer the pending form with the actual operator input via `uv run scripts/run.py resume "$RUN_ID" --data "$ANSWERS_JSON" --follow`. Plain confirmation can omit `--data`. Following, pausing and resuming keep the same attempt. Record each terminal status, including failed attempts. Preserve the completed run's logs for the result check.

```sh
uv run scripts/run.py status "$RUN_ID" > "$RECEIPTS/statuses/$RUN_ID.json"
uv run scripts/run.py logs "$RUN_ID" > "$RECEIPTS/$RUN_ID.logs"
```

Stop the timer at the first team-tagged completion. Count each distinct ID started for this level during this conversation, including that completion. A lost start response has an uncertain outcome. A15 reconciles against the team's run history before starting again. Compare every captured ID to the team's platform history and the conversation's interval. The official status projection contains no team tag. This offline check cannot establish ownership or detect a start absent from both local evidence sources.

For Codex CLI, select the exact rollout for the new conversation. Review a private copy and redact any credentials before placing the transcript in the repository. Preserve model messages and token events, with only credential values redacted. Keep the event key owner's name in usage. The variable `REVIEWED_TRANSCRIPT` below refers to that copy.

```sh
RUN_DIR="timed-runs/level-$LEVEL"
mkdir -p "$RUN_DIR"
uv run scripts/codex_usage.py "$ROLLOUT" --level "$LEVEL" --owner "$KEY_OWNER" \
    --timed-run-id "$COMPLETED_RUN_ID" --out "$RUN_DIR/usage.json"
cp "$REVIEWED_TRANSCRIPT" "$RUN_DIR/transcript.jsonl"
python3 tests/platform/timed_evidence.py --level "$LEVEL" --receipts "$RECEIPTS" --codex
```

For a custom agent, record every real API response with `scripts/usage_log.py`, call `finish` with the completed ID and preserve its reviewed `transcript.json`, `.jsonl` or `.md`. Omit `--codex` and check its rows against the actual API response usage independently. For elapsed seconds, supply `--first-request "$FIRST_REQUEST_UTC"` from observed dispatch evidence. The organizer exporters can timestamp the first response. The reconciler leaves elapsed seconds null without a dispatch timestamp. Token totals add input and output once. Cached and reasoning counts are subsets. The tool reports observed attempts only and produces no submission files.

B15 records the selected run in `SUBMISSION.md`, runs the official check, reviews the tracked files and archives the committed submission. Full timing, scoring and handover rules are in [JUDGING.md](../../JUDGING.md).

## Benchmark register regression

Run `python -m pytest -q nightshift/platform/tests tests/platform` in the locked workflow environment. With the web dependencies installed, run `(cd web && node --import tsx --test app/levels/register.test.mjs)`. The route tests write synthetic exports only under pytest's temporary directory. The cross-branch test uses A15’s actual exporter and temporary SQLite builder when installed. A skip leaves that producer gate open. They exercise the read-only catalog, capture detail, all seven Studio protocol imports and development-stage isolation. The UI test exercises both register views, recording identity, workcell/report links and an original RESULT containing false and zero.

The capture count is the number of readable controller recordings for the level. The timed-run attempt count comes from the receipts for the selected conversation. The private reconciliation summary includes an ordered status and platform ID for each distinct start. Both timestamps from the organizer status receipt are required to calculate that run's duration. Conversation elapsed time additionally needs the observed first request dispatch. The browser reads only the reviewed development and platform records.
