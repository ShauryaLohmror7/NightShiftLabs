# Designated controller host

The standard preview serves published recordings and local experiments. The optional host binding connects an authenticated operator to A15’s existing queue. A15’s existing worker retains responsibility for deployment, device ownership checks, observing runs and reconciling lost receipts.

The designated host supplies its configured `Controller`, with A02’s `PlatformHandoff` installed as the queue’s approved-version resolver. Its callbacks load independent package reviews, read current assigned-workcell evidence and check explicit operator approvals. Register reviews under their real A15 experiment and immutable version identifiers in a separate B04 workbench database. Register parent revisions before their children. Use the same host objects for the lifetime of the app.

```python
from nightshift.api.app import create_app
from nightshift.api.platform_host import ControllerHost, register_platform_review

for review in independent_platform_reviews:
    register_platform_review(workbench_store, review)

host = ControllerHost(
    queue=existing_controller,
    lookup_approval=lookup_operator_approval,
    list_approved=list_operator_package_versions,
    authorize_run=authorize_operator_run_access,
)
app = create_app(store=workbench_store, controller_host=host)
```

The host’s authentication middleware validates its server session and sets `request.state.nightshift_caller` to the verified operator identity and `request.state.nightshift_controller` to `True`. The app takes these values from trusted ASGI state. The API accepts no controller credential, role or actor fields from the browser.

- `lookup_approval(actor, experiment_id, plan_version)` returns the host’s existing explicit `OperatorApproval` or `None`.
- `list_approved(actor)` returns candidate pairs of A15 experiment ID and version. The package picker rechecks each displayed package through the canonical preflight.
- `authorize_run(actor, queue_run_id, operation)` returns a boolean for `read` or `respond`. It must check the actual run scope. Status, run context, recordings and SSE require read access. An operator response requires both permissions.

The host picker reads `GET /api/platform/packages`. `GET /api/experiments/{id}/platform-capability?plan_version=...` checks the current observation, package hash, independent review, team and assignment before enabling the launch control. Its response is advisory. `POST /api/experiments/{id}/execute` calls `PlatformHandoff.offer` and rechecks the package inside A15’s queue transaction. The header `Idempotency-Key` identifies the browser request. A15 uses the host’s approval ID as its durable offer identity. Reuse an identical key for a retry.

`GET /api/runs/{id}` returns the current queue snapshot. `GET /api/runs/{id}/operator-capability` checks the separate response permission and identifies the pending form. Submit that form through `POST /api/runs/{id}/operator-responses` with its exact ID, answers and an idempotency key. A15 holds the reservation on an uncertain resume. Check the same run and receipt before further operator action.

`GET /api/runs/{id}/platform-recording` returns the A15 queue ID and its receipted remote ID. The level becomes available when the public index contains a matching validated recording for the same team, device set, workflow, experiment, queue ID and plan version. Independent result verification remains in that published evidence.

Run the host integration suite from the repository root. Tests use an inert in-process transport and temporary databases.

```sh
uv run --frozen --project w01-hello-world --extra test python -m pytest -q nightshift/api/tests/test_platform_host.py tests/a02/test_platform_offer.py tests/a15/test_queue.py
```

## Local agent rehearsals

The Planner action submits the selected local experiment’s stored original protocol to `nightshift.runner.run_protocol`. A02 uses the deterministic A03/A04 flow, the `sim-1` offline catalog and the attributed `tests/a02/practice/reader-state.json` fixture. The worker has no provider or controller credentials. The local reader compiler checks only its constrained generated package. External commands and network connections are disabled inside the worker.

`POST /api/experiments/{id}/agent-preparations` accepts an `Idempotency-Key` and returns a durable preparation receipt. `GET` on the same URL returns the measured A02 checkpoints, independent plan version identifiers, archive digests and local scientific report. Reusing an accepted key after a server restart reads the same receipt. An interrupted or corrupted preparation remains visible with that status. A new key starts a fresh, explicit rehearsal.

The default archive is under the ignored `instance/agent-preparations/`. Each job has a private working directory, a maximum of three planning attempts, two repairs and a sixty-second orchestration budget. A separate ninety-second process timeout covers startup and cleanup.

### PF400 joint observations

On the designated A15 host, keep the controller export for the active run current. Run the separate read-only observer from that checkout with both authenticated run IDs.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller.joint_positions CONTROLLER_RUN_UUID PLATFORM_RUN_UUID --seconds 120
```

The observer keeps its position subscription open through stationary intervals until the duration limit or loss of the queue reservation, remote run, or stream. It keeps at most four reported positions per second. The three-second freshness threshold applies to each sample independently. A later update can become fresh after a silent interval. Sample timestamps are host receipt times.

When constructed with `controller_host=host`, the run-specific joint endpoint joins the host checkout's current capture and telemetry files directly, including while its Git feed runs. A preview with no host binding joins files in the atomically accepted publication instead. An exact controller start receipt, matching assigned device identity and matching server run bounds determine which samples are returned.
