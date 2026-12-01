# Execution controller handoff

The A15 working tree contains the queue, CLI and tests. A01 already integrated the first Level 1 package and A07/A14 dependencies at `e1369b5`. Please review the additional structured barcode and reader evidence in `w02-wash-check/src/w02_wash_check/phase_02_read.py` and its matching test together with `nightshift/controller/` and `tests/a15/`. Preserve A01's independent `w02-wash-check/tests/test_local_entrypoint.py` on integration. The A15 worktree's shared Git metadata is outside its writable roots. A01 owns the review, commit and integration turn.

## Platform and operator status

A15 has sent zero platform commands. The confirmed credential location is the ignored `.env` in `/Users/shaur/NightShiftLabs`. The official checker there passes team/device configuration, protected files and all Level 1 static checks. It exits 1 for B15's missing `SUBMISSION.md`. These checks verify configuration syntax. A15 is still awaiting human confirmation of the sign-up assignment. The normal local Hello World CLI could not start a TCP listener here. The actual decorated starter completed with SQLite and Prefect's in-process ASGI transport, verified by re-reading the flow run. This is local SDK evidence only.

## Server and CLI

Use `Controller(OfficialPlatform.database, OfficialPlatform(team, device_set), approved)` on the designated controller host after confirming the assignment. The `approved(experiment_id, plan_version)` server callback must return `(slug, reviewed_revision)` for an approved compiled version or raise `PermissionError`. Compute the fingerprint with `reviewed_revision(root, slug)` on reviewed bundle inputs. A15 checks it before deploy and again before start. Keep one stable database and checkout for the tenant. B02 authenticates actors and authorizes `platform` mode and access to each run before calling this facade. Fixture runners supply `source='local_mock'` and their own temporary database.

- `enqueue(actor, experiment_id, plan_version, key, after=None)` returns a receipt. Use the `run_id` of a prerequisite for `after=...`. `get(run_id)` returns the current snapshot. `events(run_id, after=sequence)` reads persisted v1 events.
- `tick()` advances or observes the oldest reserved job. Run it in the server's controller worker. `respond(actor, run_id, form_id, answers, key)` consumes a current schema-validated human answer. API adapters may map `Conflict` to 409, schema/answer errors to 422, authorization errors to 403 and transport failures to 503. Repeated accepted requests replay the original receipt.
- A lost mutation receipt holds the reservation. Use `attach_started_run(local_id, platform_id)` only after observing the matching named run. `release(actor, run_id, evidence)` records a verified terminal failure or withdraws an unstarted job. If an operator response is uncertain, observe the same run and reconcile against its platform Input tab. A second command is never sent automatically. Keep other writers off the tenant during the exclusive session.
- Deployment and mutations go through `scripts/deploy.py` and `scripts/run.py`. The read adapter uses the organizer's run log reader and status endpoint to retain untruncated payloads and exact pending form schemas. The `started` event holds `platform_run_id`. `operator_barcode` and `reader_measurement` contain the independently observed inputs; `reported_result.payload.result` is the unmodified official result object. `resume_intent` records submitted answers and `resumed` records the successful command receipt. `refresh(run_id)` retrieves late terminal logs by log ID. A14/B13 must check the observed inputs, reported result and terminal state; a completed job alone establishes no scientific verdict.

For standalone operation from the integrated checkout use `w01-hello-world/.venv/bin/python -m nightshift.controller` followed by a subcommand. `digest SLUG` works offline. Create the private ignored directory `.env.controller` with mode 0700. Its `approvals.json` has the server-side shape below. Use the actual confirmed assignment and reviewed digests. It needs no credential values.

```json
{"team":"<confirmed team>","device_set":"<confirmed set>","approved":{
  "smoke":{"v1":{"slug":"w01-hello-world","revision":"<reviewed digest>"}},
  "wash":{"v1":{"slug":"w02-wash-check","revision":"<reviewed digest>"}}
}}
```

1. `enqueue smoke v1 hello-once`, then `enqueue wash v1 wash-once --after <local-smoke-run-id>`.
2. `watch` follows one job to a pause or terminal state. Repeat for the next job after Hello World completes. Exit 3 returns the actual pending prompt and form. Send that form to the human operator. Use `respond <local-run-id> <form-id> <unique-response-key>` with the human's answer JSON on stdin, then `watch` the same job. A temporary blocked observation can be checked again with `tick`.
3. `events <local-run-id>` yields the evidence. Save the actual platform ID, terminal state, barcode, all returned wells, reported result, and operator confirmations for B14/B15. Use `refresh <local-run-id>` if terminal logs arrive late. Export only reviewed evidence. Do not copy the private state directory into the submission.
