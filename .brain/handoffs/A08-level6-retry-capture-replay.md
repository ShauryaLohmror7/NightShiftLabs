# A08 Level 6 retry timing audit

Retain the w07 timing pin at worktree base `98cde41` for this audit. The existing 150 s first preparation allowance and 15 s adaptive margin both covered the first-pair Sim 1 observations. The zero dispatch seed applies to the untimed first acquisition. Its measured dispatch delay is available before scheduling read 2. Subsequent reads target the actual first reader command plus 300, 600, 900 and 1200 s, each with the official ±30 s window.

## Capture and method

Both replays used the actual workflow and phase bodies with a deterministic clock and mock instrument commands. The measured inputs came from `evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json`. The branch snapshot ends at event 303 (SHA-256 `f30aca8acd4e705cff9f16b136f20b8730a64f72b52307e2a9da134896eccf24`), and the later read-only lead snapshot ends at event 389 (SHA-256 `b95a186d8198d3c6a4c4acd28f65ece332bbcd6d8f8d2132bd01d5023a405f1c`). Both captures end during the live L7 run. All replay offsets, slack and output handling times below are local estimates.

| Sim 1 command | Observed time (seconds) |
| --- | ---: |
| STX slot unload / load | 0.109–4.838 / 0.109–0.32 |
| PF400 STX transfer to Access2 loader | 6.115–7.546 |
| Access2 load / unload | 13.793–13.800 / 9.773–9.785 |
| VSpin 1,000 rpm, 20 s programmed | 36.653 including execution overhead |
| PF400 loader to reader | 5.249–6.724 |
| PF400 reader to STX transfer | 5.886–6.005 |
| Reader extend / retract | 0.045–0.061 / 0.046–0.206 |
| Absorbance acquisition | 3.095–3.140 |

L5 `f8acb75d-1fca-47d5-b3ae-41270bb074f9` completed and contributed carrier and 48-well acquisition observations. L7 supplied full-plate reads. L6 `edc1942e-5927-43ea-91b7-e298d7c5d64a` completed an arm transfer in 6.460 s and a shake in 62.325 s before its prewarm failure. The captured L4 failure `677eaf52-cc75-4313-a14a-605fa9659cdd` contains zero completed instrument intervals. Neither failed run provides a kinetic cycle.

The replay charges the full PF400 command duration including retreat. It adds 0.274974 s per operation, a conservative proxy from the L7 quick-spin completion to the next bucket request (events 183 and 187). Dispatch proxies use timestamp pairs from immediately staged first reads and reads already staged before the L7 wait expired. The recorded L7 second-read wait of 540 s is used only to isolate dispatch latency. Both protocols use the same robot profile and quick-spin settings. Level 6 uses only the P1 bucket movements during each cycle because CW is already in bucket 2 before T0.

## Results

The two cases alternated the observed low and high timings in opposite orders, so read 2 exercised both. Preparation took 73.982–81.813 s. The initial reserve exceeded the slower preparation by 68.187 s. The tightest subsequent transition used an 88.982 s allowance against 81.813 s of work, leaving 7.169 s before dispatch. The observed dispatch proxies were 0.169–0.250 s, well below the 15 s cap. With the later capture, read offsets from T0 were 0, 300.003, 600.013, 900.065 and 1199.922 s. The largest absolute deviation was 0.079 s rounded up. Both negative-window regression cases in the package suite passed.

After reads 1–4 the fixture completed the read, carried P1 back to STX, loaded its slot and retracted the reader within 11.107 s of the read start. After read 5 it parked P1 at OUT_1 and CW at OUT_2 with the reader retracted in 30.93–31.17 s. The two terminal PF400 routes have no exact matches in the capture; this estimate charges the slowest observed arm command (8.161 s) for each. The 389-event snapshot contains one completed VSpin quick spin. Future queue stalls, cold device delays and the L6 prewarm retry remain independent uncertainties. No live operation was requested.

## Local verification and handoff

Branch `nightshift/A08`. Scoped changes comprise the replay test, this handoff and `.brain/status/A08.json`. A01 can retain its current production source pin. No production source edit or redeployment is needed for timing on this evidence.

```sh
env -i HOME=/tmp/a08-soak-home PATH=/usr/bin:/bin LANG=en_US.UTF-8 w07-kinetic-read/.venv/bin/python -m pytest -q --color=no w07-kinetic-read/tests/replay_platform_timing.py
env -i HOME=/tmp/a08-soak-home PATH=/usr/bin:/bin LANG=en_US.UTF-8 A08_CAPTURE_ROOT=/tmp/a08-retry-snapshot-Up6Ad2 w07-kinetic-read/.venv/bin/python -m pytest --color=no -q --log-cli-level=INFO w07-kinetic-read/tests/replay_platform_timing.py w07-kinetic-read/tests/test_kinetic_read.py tests/a08
```

Branch capture replay passed both cases. The later snapshot passed 88 tests including both replay cases, 11 package tests and 75 A08 tests. The Ruff check and format check passed for the new replay file.
