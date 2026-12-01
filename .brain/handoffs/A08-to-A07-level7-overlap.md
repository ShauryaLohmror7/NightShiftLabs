# A08 to A07 • Level 7 overlap schedule

**Local candidate for the runtime coordinator.** The completed Sim 1 run took **43:48.648**. Replaying a different operation order with measured medians gives **23:40.747**, saving 20:07.901 (46.0%). Using the largest observed duration for every operation and maximum routine dispatch gives **24:51.866**. Mixed jitter puts the median just above 25 minutes. The machine-readable trace contains every command, start/end, resource claim and move for three scenarios.

## Coordinator order

1. Keep the existing setup and operator gate. Spin P1/P2 in Hettich. At standstill, expose position 1 while staging P3 on the STX port and extending the reader. Transfer P1 to the reader, then P3 directly into the still-exposed, now-empty position 1. Retract/read P1 during the replacement transfer if the reader claim is free. Close the door and return P1 to its own slot. Repeat for P2/P4 in position 2. Acquire fresh qualifying temperature and launch the P3/P4 spin.
2. Repeat that exchange at P3/P4 standstill with P5/CW as the replacements. CW comes directly from IN_1. Launch the P5/CW Hettich spin as an outstanding task holding the Hettich claim through observed standstill. This exchange sequence cuts 12 expose/close cycles to 8. It preserves all 65 transfers.
3. Prepare the P1/P2 VSpin pair at earliest actual R1 +420 s or as soon thereafter as the coordinator is ready. Spin during the P5/CW Hettich run. Gate each R2 on its own actual R1 +560 s. Keep the official window at +540 to +660 s.
4. Insert P5 R1 among the P1/P2 second reads. For the next pending plate, monitor Hettich completion until its R1 +545 s (= +635 s guarded deadline minus a 90 s handover budget). If Hettich is observed ready by that cutoff and 90 s remain before +635 s, give P5 the reader first. Otherwise start that pending plate's second-read handling and reevaluate for the next plate. Keep CW in Hettich position 2. The trace charges the full timeout when a standstill notification does not arrive in time.
5. Process G2 quick spin and both second reads. Only once both G2 buckets are clear, move CW from Hettich position 2 through Access2 into bucket 2. Quick-spin P5/CW. Return CW to IN_1 during P5's remaining wait, then acquire P5 R2 and return it to its original STX slot. Start dependent operations on observed completion. A single coordinator commits shared occupancy and robot pose. Retain the full arm claim through retreat, STX sync immediately before load/unload, and joint VSpin/Access2 exclusion. Never join long-running siblings across a read deadline.

Nominal offsets in seconds from the first device command:

| Pair | Hettich interval | VSpin interval | Sample R1 → R2 |
| --- | ---: | ---: | --- |
| P1/P2 | 68.3–274.2 | 756.8–793.5 | P1 292.4 → 877.8; P2 328.6 → 904.9 |
| P3/P4 | 347.5–553.5 | 1036.1–1072.7 | P3 571.6 → 1131.8; P4 607.8 → 1168.0 |
| P5/CW | 626.7–832.6 | 1293.1–1329.7 | P5 850.8 → 1411.0 |

## Observed critical path

The single completed capture is `evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json`, 667 events, SHA-256 `9596cdfcaad8a5da8dad47abcfe002b56570f5f8bf67f1f16b3c860f6ae1d760`. The scored span is 2628.648 s. First instrument wrapper start through last wrapper completion is 2628.642 s. The union of outer operation intervals is 1390.816 s. Their sum is also 1390.816 s because the captured run issued them serially. The remaining 1237.826 s had no instrument operation in progress.

| Device | Own operation busy (s) | No own operation (s) | Own command or arm serving its station (s) |
| --- | ---: | ---: | ---: |
| Hettich | 878.000 | 1750.642 | 960.757 |
| VSpin/Access2 | 250.863 | 2377.779 | 329.126 |
| PF400 | 214.742 | 2413.900 | 214.742 |
| Reader | 33.150 | 2595.492 | 155.434 |
| STX | 14.061 | 2614.581 | 145.262 |

Reported per-plate spin records share six physical starts. Their six unique inner intervals total 727.589 s **inside** the outer commands. Transfer receipts likewise sit within arm operations; the simulation charges the command through retreat. The third table column counts the same arm interval against both served stations when applicable. Occupied plates can still block a resource between commands.

For groups 1, 2 and 3, the whole cell was idle 309.897, 311.738 and 314.464 s before the first quick-prep unload. After preparation it again waited at the reader for 84.911 + 13.296 s, 79.455 + 11.041 s, and 87.828 s respectively. Those eight disjoint gaps total 1212.630 s. They serve the same biological incubation windows: other groups can progress during those windows, while each individual plate must still wait. The candidate critical path runs through the three balanced Hettich spins, P5's first available reader reservation, its mandatory incubation interval, then its final read and slot return.

## Sensitivity and validation

| Local scenario | Makespan | Minimum R2 margin before late edge |
| --- | ---: | ---: |
| Route-specific medians; median routine dispatch 0.186 s | 23:40.747 | 74.567 s |
| Observed maxima; all arm routes use global maximum; dispatch 0.702 s | 24:51.866 | 63.467 s |
| 500 mixed-jitter schedules | median 25:08.000; p95 25:50.408; range 24:48.191–26:08.603 | 49.763 s |
| All maxima inflated by 10% + 1 s per operation | 26:50.261 | 89.217 s |

Mixed jitter resamples each operation from its observed device-duration family, then applies independent nonnegative 0–10% and 0–1 s delays and 0.702 s routine dispatch. The seeds are fixed. These percentiles describe sensitivity to those assumptions. All tested cases had at least 20.186 s early-edge margin and 218.874 s of R1 late-edge margin (rounded). The empirical minimum R2 late-edge margin was 49.763 s across all cases. These are per-read margins; several upstream delays can consume one margin. Runtime must gate using the actual measurement and standstill timestamps. The replay approximates read command entry by wrapper entry; the largest measured difference was 0.00225 s. A cold Hettich, different robot approach poses or a platform stall beyond the observed envelope can change the outcome.

The independent chronological checker enforces balance, home/door/carrier state, warm qualification, port claims, exclusive arm/loader, one plate per location, the required route and final occupancy for each plate, all read windows and the count of six spins, ten full-plate reads and 65 transfers. The test deliberately breaks a resource reservation and a read deadline. No physical absolute lower bound is inferred from sampled operation minima.

## Reproduction

Branch `nightshift/A08`, source base `910c028`. Use the 667-event capture with the digest above. The A08 worktree also has a shorter earlier snapshot; reproduce the published numbers with the complete export.

```sh
A08_L7_CAPTURE=/tmp/a08-l7-parallel-FqJeLU/completed.json w07-kinetic-read/.venv/bin/python -m pytest -q --color=no tests/a08
w07-kinetic-read/.venv/bin/python tests/a08/test_level7_overlap.py /tmp/a08-l7-parallel-FqJeLU/completed.json /tmp/a08-level7-candidate.json
```

81 tests passed. The JSON is reproduced by the second command. Only `tests/a08/level7_overlap.py`, `tests/a08/test_level7_overlap.py`, this handoff and `.brain/handoffs/A08-level7-candidate-trace.json` belong to this audit. A07 owns runtime implementation.
