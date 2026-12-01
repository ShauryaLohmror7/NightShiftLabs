# Per-level platform evidence v1

B01 can load one JSON file per observed run from `evidence/platform/level-N/<platform-run-id>.json`. Use the exact `platform_run_id` as the platform link identifier. A01 owns the controller and publication. As of this handoff, the team has confirmed its assignment and reported an OAuth `401 unauthorized_client`. A15 worked exclusively against temporary SQLite fixtures. There is no platform evidence artifact from this implementation session.

## Offline CLI for A01

From the reviewed checkout containing the workflow manifest and `challenges/` protocol, run the following using the event workflow interpreter. `--db` accepts a consistent private controller database snapshot. Its default is `.env.controller/db.sqlite3` in that checkout.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller.export --list --db "$snapshot"
w01-hello-world/.venv/bin/python -m nightshift.controller.export "$local_run_id" --db "$snapshot"
```

The first command returns `controller_run_id`, `workflow_slug`, and `queue_status`. The second prints the published relative path. Both open SQLite with `mode=ro` and use `query_only`. They work without OAuth, `.env`, approval manifests, or a running controller. Bring only published files to the web application. The database and its directory remain private to A01.

## Run identity and refresh

The exporter checks the database assignment, per-event `platform` provenance, local run/version/sequence, the job's remote ID, and the matching `started` or `attached` receipt. A normal start additionally requires a subsequent observed platform status. The controller's observer has already checked the returned remote `id` and unique local run `name` before persisting that status. An `attached` receipt follows the controller's additional authenticated workflow-ownership check. The export trusts that database history. A receipt without the required observation, an OAuth failure, a local mock, or a replay yields no per-level file. The checked-out package's project slug and official `Level N` display name determine the level. Use the reviewed checkout for the recorded job.

Re-export after A01 has collected new observations. Within a run, platform log IDs deduplicate repeated log lines. The exporter serializes publication, snapshots SQLite, and atomically replaces the per-run file. Identical exports preserve the file's modification time. A stale snapshot with an earlier final evidence sequence cannot replace newer published evidence. A failed export preserves an existing file.

## JSON contract

| Field | Meaning |
| --- | --- |
| `schema_version`, `source` | Strings `1` and `platform` |
| `platform_run_id`, `level`, `workflow_slug`, `team_name`, `device_set` | Exact remote run ID, integer level, deployed job slug and recorded controller assignment |
| `workflow_status`, `terminal_state` | Most recently observed platform status. `terminal_state` is `COMPLETED`, `FAILED`, `CRASHED`, `CANCELLED`, or null |
| `start_time`, `end_time` | UTC ISO 8601 strings ending in `Z` when present in the recorded platform observation, otherwise null. Current controller records retain `endTime` as `end_time`. A local receipt timestamp cannot establish the platform start time |
| `scientific_verdict` | `unverified`. The controller DB contains no independent verification report. The reported `passed` field and the platform terminal state have separate meanings. B13 can pair an independent verifier report with this run |
| `reported_result`, `original_result_line`, `result_sequence` | Latest observed RESULT object projected onto protocol fields, the exact safe original `RESULT ` line, and its controller event sequence. Null until observed. If a RESULT contains excluded data, the projection is available and the original line is withheld as null |
| `timeline` | Ordered by persisted event `sequence` with gaps for excluded records. Each entry has `kind`, `sequence`, and UTC `observed_at` (controller recording time). A log includes `log_id` and its own UTC `logged_at` when available. Late logs retain their true log times and appear at their collection sequence |

Timeline kinds:

- `remote_identity` carries `receipt` (`started` or `attached`).
- `run_state` carries the observed `status`, optional `end_time`, and the first observation of each pending `form` with `form_id`, `prompt`, and `fields_schema`. The schema contains the observed, protocol-declared properties, required fields and supported scalar constraints. Local enum references are resolved. Sensitive prompts can be null. `operator_prompt_logged` preserves a distinct prompt log with its timestamp. A UI can link it to the last part of the controller's `node-id/log-id` form ID.
- `operator_answer_accepted` carries `form_id`, `submitted_at` and `answers` from the matched submission and successful resume receipt. A lost or pending resume has no accepted answer. `operator_barcode` carries a barcode separately logged by the workflow.
- `reader_measurement` carries observed well-to-OD `readings` and `wavelength_nm` when recorded. Earlier bare well maps are supported. Native `WellIds` and `Absorbances` retain device order when recorded, along with observed `Wavelength` and `Bandwidth`. The exporter never reconstructs a missing raw observation from the final RESULT.
- `reported_result` carries `result` and `original_line` for each distinct result log. Its latest entry is also indexed at the top level.

The public field selection uses `nightshift.intake.extract_intake` with the level's reviewed protocol. It includes the protocol's operator fields and the SDK confirmation booleans. It excludes private additions, schema defaults, credentials, raw command output, approval configuration and free-text recovery notes. Nested result fields come from the published result shapes. An unseen protocol must supply its real output declarations before its result can be exported. Flat declarations support scalar values; nested output requires a reviewed structure. Fixture exports exist only in pytest's temporary directories.

## Integration check

`w01-hello-world/.venv/bin/python -m pytest -q tests/a15/test_export.py tests/a15/test_queue.py` passed 33 tests. Coverage includes all seven published protocol shapes, both resume receipt states, native and normalized reader shapes, UTC conversion, original RESULT line preservation, redaction, identity refusal, stale snapshots, concurrent writes and failure during replacement. Run on branch `nightshift/A15`; scoped source paths are `nightshift/controller/export.py`, `nightshift/controller/_public_fields.py` and `tests/a15/test_export.py`.
