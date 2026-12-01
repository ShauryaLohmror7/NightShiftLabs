# B02 HTTP integration handoff

The B02 worktree on `nightshift/B02` contains the typed v1 routes under `nightshift/api/`. The base is `9b82209`. The available integration ref `origin/main` at `70fb27e` has the same frozen HTTP contract and ownership map. B01 can review and commit the files listed in `.brain/status/B02.json`. The linked Git index and refs are outside the worker's writable roots.

## Running the backend

After integrating B04, run `uv run --frozen --project w01-hello-world python -m nightshift.api` from the repository root. The server binds to `127.0.0.1:8100` and uses `instance/nightshift.sqlite3`. B01's existing same-origin proxy and fixture router are supported. The default accepted web origins are loopback on port 3000. For a different local web port, pass its origin to `create_app(web_origins=(...,))`. The API reads no controller credentials.

## Dependencies and next integration steps

- B04's synchronous store supplies the application IDs’ records, immutable revisions, run status, reports and transactional receipts. B03's `parse_cursor` and `stream_events` serve committed B04 events. Check run existence before streaming. Last-Event-ID takes precedence over the query cursor.
- A03's frozen `extract_spec` facade loads when installed. A02 should supply its published planning, validation, stress, schedule and mock run interfaces to B01/B02. The backend composition point is `nightshift.api.create_app(services=Services(...))`. The callable types in `nightshift/api/services.py` describe the HTTP adapter side. An unavailable service yields a v1 503. Plan construction must preserve the experiment, parent and revision reason. Report IDs and evidence are checked in storage.
- Local start and response callbacks receive the active B04 transaction. Stage local work, events or a queue record there. Keep network I/O outside the transaction. A successful response callback must advance the run beyond its pending form or install a fresh form ID. Retries replay the original durable receipt.
- A15 owns platform authorization, the approved immutable version, the execution queue, reconciliation and the SDK run ID. Its queue and resume call mechanics are pending agreement. The API returns 403 to browser platform mutations and 503 to a trusted controller until that queue is connected. The B02 branch has zero platform runs. A15/B02 should agree durable command acceptance and replay semantics before enabling dispatch.
- The default idempotency principal is the single local workbench. A trusted server-side identity layer can populate `request.state.nightshift_caller`. HTTP headers cannot grant identity or controller privileges.

## Verification

The B02 tests live under `nightshift/api/tests`. Include this directory explicitly in the integration gate. From an integrated checkout with B03 and B04, run:

```sh
uv run --frozen --project w01-hello-world --extra test python -m pytest -q nightshift/api/tests tests/platform tests/foundation nightshift/events/tests nightshift/storage/tests
```

For the worker run, a temporary Python import path combined B02's API with local copies of the B03 and B04 workers’ modules. This exercised the actual SQLite transactions, restart behavior, event cursor and framing. A02 behavior used local test doubles. The session ran the following commands from the B02 root:

```sh
PYTHONPATH=/private/tmp/nightshift-b02-integration ../../NightShiftLabs/w01-hello-world/.venv/bin/python -P -m pytest -q nightshift/api/tests tests/platform tests/foundation /private/tmp/nightshift-b02-integration/nightshift/events/tests /private/tmp/nightshift-b02-integration/nightshift/storage/tests
../../NightShiftLabs/w01-hello-world/.venv/bin/python -m pytest -q tests/foundation tests/platform
git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py
```

The combined suite passed 81 tests and 34 subtests. The standalone foundation and platform suites passed 32 tests. The protected-file comparison returned 0 with an empty diff.
