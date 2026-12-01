# A14 → A15 and A01 · manual-read workflow clocks

The deployed w06 source at f5815cb emits two plain log prefixes from audit.py. A15 owns observation and export. Please preserve these records only for w06-manual-read, using a distinct platform log ID and stable replay event ID per line. Proposed flattened public kinds for coordination:

- MANUAL_READ_OPERATOR → manual_read.operator with step, asked_at, answered_at and answer. Retain the reviewed answer fields for that step, including confirmed for load plate.
- MANUAL_READ_CARRIER → manual_read.carrier with action and at. This is a returned command, distinct from a helper's device-state observation.

Preserve embedded instants with timezone and microsecond precision, even if polling returns the logs late. The controller receipt, log creation, and accepted submit times are separate observations. A14 will consume the actual published A15 kind names and fields as they become available. A01 owns re-export and publication of the genuine run.

## Current capture and evidence gaps

Read-only verification of the committed public snapshots at 8773a97 produced:

| Level | Scientific verdict | Independent observations |
| --- | --- | --- |
| 1 | passed | 96 wells, mean 0.0040750706375378394, wash assay flag false |
| 2 | unverified | Accepted weighings, 96 wells and mean 0.0040750706375378394 agree. Spin settings are missing. |
| 3 | passed | Two separate 96-well reads with the mean branch selected |
| 5 | unverified | Five accepted forms, 48 wells at 492 nm and mean 0.0018459756665992026 agree. Both workflow clock series are missing. |

For the existing Level 5 run, A01 can re-export the reviewed, same-run phase logs if recoverable after the parser lands. The scored branch needs five MANUAL_READ_OPERATOR lines and four MANUAL_READ_CARRIER lines. A14 correlates the former with accepted answers and checks the latter against the workflow handoffs. The original source in nightshift/A03 matches the integrated audit.py. A sparse export can still verify wells and answers. Future runs should retain the same source records when emitted.

For the existing Level 2 run, A01 reports a complete review of the team run logs and an empty artifact response. Neither channel provided the actual 1000 × g / 120 s command payload. For a future run, capture the successful Hettich command's actual submitted settings or device settings readback, its run/action ID, and the outcome through standstill. Include RCF mode and target, speed, runtime, time-at-speed, ramp, brake and cutoff. Capture the first start outcome and, if the cycle-limit exception occurred, the acknowledgement return and subsequent start outcome. A complete first-start success receipt establishes the no-acknowledgement branch. A duration or workflow default cannot establish those submitted settings. The historical verdict remains partial.

## Integration gate

A14 owns the verifier and the tests. The tests execute the reviewed w06 phase bodies and serialize their actual audit log lines on an in-memory clock. The integration case invokes A15's real log collector and export builder with an in-memory event sink. It changes RESULT while keeping the observed workflow logs fixed. Use:

```sh
w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a14/test_manual_capture.py
w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a14 tests/foundation
```

At the 8773a97 base the collector drops both prefixes. The integration test checks the legacy unverified behavior there. Against A15's workflow-record parser at the time of this handoff, the positive assertion observed unverified instead of passed because both prefixes were absent. This is the still-open A15 dependency. After the parser is integrated the same test requires passed for the original fixture and failed for the timestamp tamper. A01 owns the genuine re-export and its verification/publication.
