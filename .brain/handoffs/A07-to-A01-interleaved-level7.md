# A07 to A01 — interleaved Level 7 candidate

**Estimated makespan 24:41.714**, down 19:06.934 (43.63%, 1.77×) from genuine v5 at 43:48.648. The candidate runs the actual Level 7 physical step wrappers. This estimate covers command time and read-window waits. Platform orchestration and connector latency can use the 18.286 s margin to 25 minutes. The genuine timing source is the completed, scientifically verified Sim 1 run `5f456f1c-a68b-4b1b-8200-8b6e7f185e9d` at commit `2621e7d`. The branch-local fixture retains all 33 PF400 durations by plate/route/occurrence and all other 121 connector operation durations by type/occurrence. The original serial package, reconstructed from its reviewed Git blobs, took 2612.678 s on the same virtual clock, 15.971 s faster than its genuine run. [Measurement receipt](A07-L7-interleaved-candidate-evidence.json)

| Candidate scenario | Makespan | Per-plate second-read spacing, seconds (P1–P5) |
| --- | ---: | --- |
| Genuine v5 command-duration replay | 24:41.714 | 541.0, 541.0, 541.0, 541.0, 541.0 |
| Non-arm commands take 15% longer, same genuine routes | 26:50.049 | 541.0, 541.0, 541.0, 541.080, 541.0 |
| Conservative fixture, 18 s arm placement + 2 s retreat | 31:23.400 | 616.5, 612.5, 566.0, 545.0, 545.0 |
| Conservative fixture, 30 s arm placement + 2 s retreat | 36:40.400 | 597.5, 630.5, 604.0, 604.0, 545.0 |

## Sequencing and recovery

The five original phase checkpoint symbols remain. Each phase receives the preceding phase's completed cell and passes the updated ledger to the next. Within a phase, two coroutines can share that same object only for a named disjoint Hettich operation. No concurrent Prefect phases exchange cloned cell snapshots.

The first sample's acknowledged exit frees its rotor position for the next pair. During that next Hettich spin, the preceding pair leaves its own slots, loads into the Access2, and quick-spins. The next pair starts its first reads while the preceding pair's second-read windows advance. P1’s remaining window, observed first-read service time and measured arm travel determine whether P5 and CW can load early or urgent second reads run first. A sample waits in its VSpin bucket until near the time needed to begin transport. After the arm acknowledges a Hettich-to-reader transfer and retreat, the Hettich door closes concurrently with reader work. The original checks validate the actual acquisition timestamp after device resolution and use it to calculate each well's OD/min.

The PF400, reader, STX transfer station and Access2 retain command-scoped claims. Each balanced spin invalidates prior standstill evidence and retains its rotor reservation until the command acknowledges standstill or the run goes stale. Inside the Hettich overlap, foreground moves take the disjoint resources in their own A08 tickets. A foreground failure drains an already-issued Hettich command. A lost acknowledgement blocks new dispatch; an uncertain transfer leaves the affected location unknown. Retry counts are zero. Tests audit all claims, verify 33 robot, 20 STX and 12 loader moves, six balanced spins, ten acquisitions and the final five slots plus CW on IN_1.

## Verification

Run the following from the A07 worktree root on `nightshift/A07`.

```sh
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no -o junit_family=legacy --junitxml=/tmp/A07-interleaved-final.xml w08-five-plates/tests tests/a07 tests/a08 tests/a14 tests/foundation
```

346 passed, 1 opt-in test skipped. The XML records each makespan and the five read windows. The suite includes uncertainty during an overlapping Hettich cycle, a physically moved bucket with lost acknowledgement, wrong temperatures, late acquisition, cross-device ownership and the official bundle entrypoint.

```sh
mkdir -p /tmp/A07-native-scaled-home/.prefect
env -i HOME=/tmp/A07-native-scaled-home PATH=/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false NIGHTSHIFT_L7_SCALED=1 PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no w08-five-plates/tests/test_native_interleaved.py
```

1 passed in 53.60 s. This separate native run used real Prefect orchestration, in-process ASGI and local hardware doubles at 30× clock speed. Six flows completed and all scientific, ownership, timing and inventory assertions passed. The scaled clock measured 1504.326 s including accelerated orchestration overhead. No platform run was started.

```sh
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no tests/a04/test_reviewed_protocols.py
```

24 passed, 13 failed. All 13 failures report the candidate source fingerprint through `planning.reviewed_package`. A01 and the manifest owner must review and register a new package before promotion. The reviewed v5 artifact and genuine run remain intact. The linked Git index is outside the worker's writable roots. The complete candidate is the scoped working diff on base `410f398`. Changed paths and prerequisites are recorded in `.brain/status/A07.json`.

## Full-speed local validation

The first, conservative real-clock soak launched early. It uses the interleaved rotor schedule before the final door-close optimization. Supervisor PID **51242**, pytest PID **51244**. A separate supervisor, PID **57364**, is queued for the final candidate and the reviewed-v5 command profile, starting only after the conservative run exits. It pins 52 source and fixture files with SHA-256. No two wall-clock simulations run concurrently.

```sh
base=w08-five-plates/tests/soak-artifacts
cat "$base/20261201T135639Z-51239/status.json"
cat "$base/20261201T140724Z-57362/status.json"
tail -f "$base/20261201T135639Z-51239/journal.jsonl"
```

The final candidate journal will appear under `20261201T140724Z-57362` when its pytest process starts. A terminal pass requires `status.json` with exit 0 and `verified.json`. Both verdicts were pending at handoff. A new standalone run of the final profile can be reproduced once the existing jobs finish:

```sh
w01-hello-world/.venv/bin/python w08-five-plates/tests/supervise_soak.py --profile reviewed-v5
```
