# Responses composition for A01, A09 and B02

A05 based this change on `bc20d62`. The catalog was already integrated. A01 should integrate A04's `nightshift.planning.event_planner` with these changes. The test command below loads the adjacent A04 source directly while the packages are in separate worktrees.

## Server interface

`from nightshift.model_api import Budget, Composition, compose_protocol`

Call `compose_protocol(experiment_id, protocol_text, device_set=device_set, model=model, use_openai=True, budget=Budget(...))` on the server. Keep model access opt-in. The server process supplies `OPENAI_API_KEY`; the caller selects the model. The adapter binds A03 intake and A04 planning to the official Responses client with zero automatic retries. For offline development, pass `create_response=fake` in place of live opt-in.

Check `result.status`. A `candidate` contains canonical `result.spec` and `result.plan` for A09 validation. `result.model_dump(mode="json")` serializes the artifact for B02. A `blocked` result carries the stage, an ErrorEnvelope, any completed spec, and the request receipts available at the time. Intake questions live at `spec.ambiguities`; planner clarification questions live in the ambiguity issue. A candidate still requires state and scientific validation. This module has no execution or deployment entry point.

The protocol digest uses the exact UTF-8 bytes. The catalog digest covers the scoped metadata actually sent. Receipts identify the stage, request start, response ID, provider model/status and reported token counts. The artifact labels its transport and development/timed-run mode. Unknown usage stays null. Input-byte reservation plus framing headroom limits admission before dispatch. The provider's returned counts determine consumption; an observed overrun blocks further progress. HTTP timeout is capped by the remaining composition time and late responses block progression.

## CLI and accounting

In the integrated checkout, the CLI takes a UTF-8 protocol file. A01 owns live acceptance and can run this with the intended environment and caller-selected values.

```sh
uv run scripts/nightshift-model.py protocol.txt --experiment-id demo --device-set "$DEVICE_SET" --model "$MODEL" --use-openai
```

Stdout contains one JSON artifact. Exit 0 means candidate; exit 2 means blocked. The development CLI writes its artifact to stdout. Only explicit `--timed-level N --key-owner NAME` routes live usage through the organizer's UsageLog to `timed-runs/level-N/usage.json`. Supply the event key and official timed-session context per JUDGING.md. Finishing the official run ID and collecting the transcript remain controller tasks. Per-composition budgets default to two requests, 96,000 combined tokens, 12,000 maximum output tokens per request, 120 seconds total and 45 seconds per request.

## Offline verification

From A05, with the adjacent A04 worktree, the focused suite passed 21 tests. The full command passed 368 tests. Both used fixtures for model calls. The CLI tests exercised development output, isolated temporary timed-run usage, conflicting logs and UTF-8/CRLF preservation.

```sh
w01-hello-world/.venv/bin/python -c 'import nightshift, pytest; nightshift.__path__.append("../A04/nightshift"); raise SystemExit(pytest.main(["--import-mode=importlib", "--color=no", "-q", "tests/a05/test_model_api.py"]))'
w01-hello-world/.venv/bin/python -c 'import nightshift, pytest; nightshift.__path__.append("../A04/nightshift"); raise SystemExit(pytest.main(["--import-mode=importlib", "--color=no", "-q", "tests", "w01-hello-world/tests", "../A04/tests/a04/test_planning.py"]))'
```

In an integrated checkout the focused test target is simply `tests/a05/test_model_api.py`. A05 left the scoped files for A01 to commit; this sandbox has read-only Git metadata.
