# Level 5 terminal audit refresh

A01 can integrate the uncommitted A15 diff based on `515c27f` and refresh the **existing completed local job** in the controller checkout. The refresh rereads its authenticated, paginated run logs, verifies the same remote identity and terminal state, then appends newly recognized log IDs. Export the same local job afterward. Recompute the scientific report from that refreshed capture with A14's manual-read verifier before publishing a verdict.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller refresh "$local_run_id"
w01-hello-world/.venv/bin/python -m nightshift.controller.export "$local_run_id" --update-register
```

These instructions are for A01. A15 tested with a temporary terminal database and an in-memory transport.

The v1 timeline and replay use A14's requested event kinds. `manual_read.operator` preserves the emitted `step`, `asked_at`, and `answered_at`. Its event timestamp is the workflow's answer instant. A matching `operator_answer_accepted` supplies `answer`, `form_id` and `accepted_event_id`. Each step has its own allowlist. Repeated decisions require equal counts, distinct nonoverlapping workflow intervals and matching answers in accepted-receipt order. An absent, conflicting or ambiguous receipt leaves those three fields absent. No workflow timestamp is taken from a controller receipt.

`manual_read.carrier` preserves the emitted `action` and `at`. Its event timestamp is the returned-command instant. The payload retains the source timestamp strings at microsecond precision, alongside separate platform log and controller receipt times. One retract record yields one retract observation, regardless of earlier gaps. Each genuine platform log ID is collected once. The capture remains scientifically unverified until A14's report is bound.

B01's canonical importer and A14's timeline/replay validation both accepted the refreshed offline fixture. The active A14 verifier's 12 manual-read tests passed with the A15 controller loaded, including the complete 48-well fixture and one-microsecond RESULT tampering.
