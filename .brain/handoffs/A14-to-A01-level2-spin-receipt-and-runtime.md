# A14 to A01 — Level 2 spin verification and the ten-minute limit

Branch `nightshift/A14`, base `98cde41`. Scoped working-tree diff for lead review. A01 owns evidence publication and future run selection.

## Verification

The offline test runs the W03 workflow, phases and helper bodies with A03's mock instrument services. It records the answers returned to the weighing phase, collects the emitted command and reader records, and passes them through A15's in-memory export path. The verifier takes each input from its own event and compares it with the original RESULT and its projection.

At 19.5/16 g followed by 16.1/14.1 g, the first pair requires a repeat and the second is accepted at exactly 2 g. Direct standstill and a refusal followed by one acknowledged retry both pass. The expected spin has 1000 × g, 120 s at speed, ramp/brake 9/9 and 50 rpm cutoff. Each dispatch is checked, including RCF mode, 2930 rpm and the documented 104 mm SBS rotor radius. The receipt exposes submitted settings and returned start/standstill times. It does not contain a speed trace or a separate configuration readback. The 96 fixture readings independently give mean OD 0.0475.

Three differences greater than 2 g give the verified stop RESULT. A spin completion during that branch fails verification. Other regressions cover a changed well with an unchanged RESULT, an additional spin, an unsupported maintenance claim, a read before standstill, and matching-but-wrong command and RESULT runtime. A15 rejects a wrong-device receipt or an acknowledgement outside the recovery window. Without an admissible completion the command remains unverified. Spin findings cite the command log's replay ID, weighings cite accepted form IDs, and the mean cites the reader event.

The historical capture has one accepted 92.4/92.4 g weighing and a 492 nm read of 96 wells with mean OD 0.0040750706375378394. It has generic spin start/completion events (controller sequences 43/44) and lacks the submitted settings and returned maintenance path. Its independent verdict remains **unverified**. For a future genuine success export the only missing spin input in this evidence pattern is one scoped `hettich.spin.completed` from that same run. Retain the existing accepted forms, raw read, original RESULT and terminal state. The offline result applies only to the fixture.

## Historical elapsed time

Source: `evidence/platform/level-2/1c2a016f-1b7e-45af-b524-b15af25438e6.json`. The platform run clock goes from 12:14:19.117 to 12:26:54.716 UTC on 2026-12-01, **755.599 s**, or **155.599 s over** the 600 s scored limit in `JUDGING.md`. The RESULT log arrived on the platform log clock at 12:26:54.687, 755.570 s after start. Scheduled time before the start and controller observation after completion are outside this calculation. This is a completed historical run. The organizers' scripted operator and stop-at-limit rule govern a scored run.

| Observed span | Seconds |
| --- | ---: |
| Hettich configure/start through standstill | 265.503 |
| BioShake timed shake | 123.342 |
| Four rotor positioning and opening operations | 47.714 |
| Four rotor door closures | 36.250 |
| Clamp secure/release, carrier extensions/retractions, and absorbance read | 5.637 |
| **All instrument helper spans** | **478.446** |
| Eight prompt logs through the first instrument helper start following each prompt | **273.957** |
| Remaining run time outside those disjoint spans | **3.195** |

The 265.503 s operation agrees in duration with the documented approximately 265 s cycle in `DEVICES.md`. Duration alone cannot establish submitted settings. Replaying these observed helper durations leaves **121.554 s** under the scored limit for everything else. The 3.195 s residual includes intervals between logged operations and run boundaries. The capture cannot assign it all to runner overhead.

Each accepted form ID ends with its prompt's log ID. Times below are seconds. “Seen” means the controller recorded the prompt, “submit” is the resume intent, and “accepted” is the controller's recorded successful resume. The last column ends at the next workflow-side instrument start. The first and last columns cross clock domains, so they are observed UTC differences subject to clock skew. The two middle columns use controller timestamps.

| Handoff (prompt / acceptance sequence) | Log → seen | Seen → submit | Submit → accepted | Accepted → next start |
| --- | ---: | ---: | ---: | ---: |
| Load shaker (6 / 9) | 5.987 | 28.463 | 2.040 | 4.733 |
| Weigh and scan (11 / 14) | 9.722 | 43.554 | 2.628 | 4.734 |
| Load rotor sample (16 / 19) | 1.857 | 4.981 | 2.890 | 0.637 |
| Load rotor counterweight (21 / 39) | 1.247 | 59.294 | 2.029 | 7.878 |
| Unload rotor sample (47 / 50) | 5.804 | 4.156 | 4.099 | 6.259 |
| Unload rotor counterweight (56 / 59) | 8.551 | 4.411 | 17.565 | 9.823 |
| Load reader (66 / 69) | 6.997 | 4.338 | 1.929 | 7.047 |
| Unload reader (80 / 83) | 3.338 | 3.747 | 2.733 | 0.487 |
| **Total from unrounded intervals** | **43.503** | **152.944** | **35.912** | **41.599** |

The 59.294 s counterweight-load interval includes two AWAITING_INPUT snapshots (22 and 37). The capture measures how long the form remained pending. It cannot divide that interval into hands-on work, time before a person noticed the prompt, and runner idle time. The 17.565 s unload submit-to-accept interval is directly visible, but its split between API latency, observation delay and runner scheduling is unavailable. Even removing the whole 152.944 s seen-to-submit interval would leave 602.655 s with the other observed intervals fixed.

## Minimal changes to consider

1. For team-operated runs, stage the balance, counterweight and barcode scanner and keep the assigned operator at the current form. Present the next instruction as soon as the pending form appears. The first load, weighing and counterweight load account for 131.311 s of observed seen-to-submit time. Require the actual weighing and all eight physical handoffs.
2. In the owner-controlled resume path, measure first pending-form detection, notification, answer arrival, submit call/return, and workflow pause return. Retain form IDs and elapsed times from each process's own clock. Remove any measured redundant wait between a ready answer and submission, or between a successful resume and continued work. A faster file-export follower alone changes visibility, not run time. The export cannot predict how much time a runner change will save with the organizers' operator.

Keep the prescribed shake and at-speed spin, standstill, door/clamp interlocks and reader acquisition. A01 can use this breakdown to prioritize future runs.

## Review and reproduction

Implementation: `nightshift/verification/_spin_down.py`, `nightshift/verification/advanced.py`, `nightshift/verification/_capture_inputs.py`. Tests: `tests/a14/test_spin_capture.py`, `tests/a14/test_workcell_records.py` (shared in-memory export fixture). Coordination: this handoff and `.brain/status/A14.json`.

```sh
env -i HOME="$(mktemp -d)" PATH=/opt/homebrew/bin:/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false PYTHONPATH="$PWD:$PWD/w03-spin-down/src" w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=short tests/a14 tests/a15/test_spin_receipt.py w03-spin-down/tests/test_spin_down.py
```

142 passed in 3.86 s. The historical timing regression pairs original prompt IDs, checks disjoint spans, and reproduces all four interval totals. The in-memory L2 harness opens no controller database. A15 parser tests use their own temporary fixture stores.
