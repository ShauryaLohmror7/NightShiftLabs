# A08 Level 6 real-clock soak

Passed on `nightshift/A08`, base `57a4d81`, 2026-12-01. The fixture started at 2026-12-01T12:14:32.078557+00:00 and finished at 2026-12-01T12:40:26.492364+00:00, with 1554.497 s of monotonic elapsed time. Handoff prepared at 2026-12-01T12:40:38+00:00.

| Read | Actual start (UTC) | Target after T0 (s) | UTC error (ms) | Monotonic time since T0 (s) |
| ---: | --- | ---: | ---: | ---: |
| 1 | 12:20:08.870972 | 0 | +0.000 | 0.000000 |
| 2 | 12:25:08.868389 | 300 | -2.583 | 300.009653 |
| 3 | 12:30:08.870804 | 600 | -0.168 | 600.024305 |
| 4 | 12:35:08.871545 | 900 | +0.573 | 900.025440 |
| 5 | 12:40:08.872161 | 1200 | +1.189 | 1200.037639 |

The read adapter recorded each timestamp on entry, before the simulated acquisition. The official tolerance is ±30 seconds. All 96 fixture slopes matched the supplied rate within 0.000001 OD/min. The fast suite also exercised nonuniform slopes and pre-dispatch and post-dispatch missed windows.

Prefect recorded 11 completed native runs (parent and 10 phases). Mixing and prewarming overlapped for 61.961717 s. Each read entered with a freshly loaded SDK context, zero SDK device objects and a round-tripped cell checkpoint. All eight phase inputs containing a cell persisted six device names as strings. Each of the 37 transfers paired a start with an observed completion, preserved exclusive occupancy and agreed with the mock device location. No instrument interval overlapped another interval on the same recorded resource. P1 finished at OUT_1 and CW at OUT_2 with the reader retracted and the Hettich door closed.

## Reproduction and outcomes

Run from the worktree root with the integrated locked w07 environment. The elapsed-time test is collected only when selected by path and enabled explicitly. Omitting `NIGHTSHIFT_SOAK_REPORT` writes into pytest's temporary directory.

```sh
env -i HOME=/tmp/a08-soak-home PATH=/usr/bin:/bin LANG=en_US.UTF-8 NIGHTSHIFT_L6_SOAK=1 NIGHTSHIFT_SOAK_REPORT="$PWD/.brain/handoffs/A08-level6-realtime-soak.json" PREFECT_SERVER_ANALYTICS_ENABLED=false w07-kinetic-read/.venv/bin/python -m pytest -q --color=no --tb=short w07-kinetic-read/tests/soak_kinetic_read.py > /tmp/a08-soak-pytest.log 2>&1
```

1 passed in 1560.89s (0:26:00).

```sh
env -i HOME=/tmp/a08-soak-home PATH=/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false w07-kinetic-read/.venv/bin/python -m pytest -q --color=no --tb=short w07-kinetic-read/tests/soak_kinetic_read.py w07-kinetic-read/tests/test_kinetic_read.py tests/a08
```

86 passed, 1 intentional skip (elapsed-time opt-in).

```sh
/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check w07-kinetic-read/tests/soak_kinetic_read.py && /Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff format --check w07-kinetic-read/tests/soak_kinetic_read.py
```

passed.

```sh
git diff --check && git diff --exit-code HEAD -- scripts/deploy.py shared/src/shared/devices.py AGENTS.md
```

passed.

## Scope and dependencies

The change comprises the opt-in test, its sibling timing JSON in this handoff directory, this note and `.brain/status/A08.json`. The test uses A06's in-process Prefect API, the w07 package fixture, integrated A07/A08/A14 primitives and A01's event emitter. Operator input, instrument responses and command latencies are fixtures. The SDK and Prefect phase engine, read scheduling, UTC and monotonic clocks run locally. Device transport was blocked and external audit delivery stubbed. The restore check covers same-process SDK checkpoint reload. Cross-process recovery, platform dispatch latency and concurrent external workcells remain unmeasured.

The elapsed run used the initial test instrumentation. After it finished, the additional recording and serialized-parameter assertions in the delivered test were checked against that run's JSON and native Prefect SQLite database. Phase names were joined by run name and verified against UTC start, end and state. No second soak was launched. No production fix was required. A01 can collect the four scoped paths for integration. The worker's Git metadata is outside its writable roots.
