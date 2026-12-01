# Manual workflow timing audit for A01, A14 and A15

Branch `nightshift/A03`, base `910c028597a95d232b9a497843f5d69e29283919`. All times below are seconds. The deployed workflows and the four original captures remain available. The only code addition is an offline benchmark under `tests/a03`.

## Level 2 decision

Keep the successful W03 instrument sequence. The genuine platform run took **755.599 s**, 155.599 s over the official limit. With the same instrument and inter-step times, the eight successful handoffs together must take **less than 118.358 s**, measured from the prompt log through the next instrument helper start. The public rules say the scoring script fills forms and credits the requested physical actions. They publish no response cadence. A sub-600 s run is plausible with prompt responses, but this capture cannot predict a scored finish. The scoring stop applies even if the run is close to finishing. [Scoring rules](../../JUDGING.md#the-scored-run) · [Operator rules](../../CHALLENGE.md#operator-steps)

| Disjoint wall-clock component | Genuine duration |
| --- | ---: |
| Shaker timed mix | 123.342 |
| Hettich configuration and start through standstill | 265.503 |
| Four rotor positioning/open calls | 47.714 |
| Four door closures | 36.250 |
| Clamp, reader motion and read | 5.637 |
| Eight prompt-to-next-helper spans | 273.957 |
| Remaining run boundaries and gaps | 3.195 |

The original worker timestamps show handoffs of 41.222, 60.637, 10.365, 70.448, 20.318, 40.350, 20.312 and 10.305 s. Pairing accepted form IDs to prompt log IDs divides their total into 43.503 s from log to detection, 152.944 s from detection to submission intent, 35.912 s from submission to observed acceptance, and 41.599 s from observed acceptance to the next dispatch. The outer two intervals span different clocks. Acceptance is a controller observation. The final interval includes worker wake-up, input loading and downstream dispatch. Removing all 152.944 s alone leaves **602.655 s**. Removing all 41.599 s alone leaves **714.000 s**. An observer or export finishing sooner saves time only if it also advances submission or workflow execution. [Genuine capture](../../evidence/platform/level-2/1c2a016f-1b7e-45af-b524-b15af25438e6.json) · [A14 interval matrix](A14-to-A01-level2-spin-receipt-and-runtime.md)

| Successful branch | Handoffs | Break-even mean per handoff | At 10 s end to end | At 15 s end to end |
| --- | ---: | ---: | ---: | ---: |
| First weighing accepted | 8 | 14.795 | 561.642 | 601.642 |
| Second weighing accepted | 9 | 13.151 | 571.642 | 616.642 |
| Third weighing accepted | 10 | 11.836 | 581.642 | 631.642 |

Each row holds the **481.642 s** outside the eight historical handoffs fixed and replaces their entire latency. A repeated weighing adds another prompt-through-resumption interval before the next weighing decision. These successful-branch scenarios assume negligible extra form processing and the same spin path. Additional processing, maintenance recovery or service delays consume the indicated margin. Three rejected weighings follow the shorter stop branch. The historical spin command payload and maintenance outcome are unverified.

## Worker polling experiment

Both official pause helpers use the installed Prefect 3.6.29 async pause implementation with its 10 s default. After saving a form it sleeps before its first state check and between checks. The public development follower separately polls at 5 s by default. Its cadence does not specify the organizer's submission latency. [Official helper](../../shared/src/shared/utils/operator_input.py) · [Development follower](../../scripts/run.py) · [W03 dependency lock](../../w03-spin-down/uv.lock)

The benchmark executes the installed Prefect loop with the real confirmation form type, virtual sleep, in-memory form persistence and a fake state service. Every form must load its accepted answer before the pause returns. The test substitutes 2 s for the worker poll interval only in the candidate. Times in this table cover the eight virtual waits. Setup, network RTT, form retrieval and dispatch cost zero in this experiment.

| Answers visible to the virtual worker | Current 10 s interval | Candidate 2 s interval | Reduction | State reads, current → candidate |
| --- | ---: | ---: | ---: | ---: |
| 2 s after each form is ready | 80 | 16 | 64 | 8 → 8 |
| 11 s after each form is ready | 160 | 96 | 64 | 16 → 48 |
| Historical log-to-observed-acceptance offsets used as input | 270 | 240 | 30 | 27 → 120 |

On the historical proxy the current model leaves 3.957 s of the observed 273.957 s unexplained. Holding that difference and the historical answer offsets fixed, the candidate projects **725.599 s**, still 125.599 s over. The proxy uses controller acceptance as if it were the instant a resumed state became visible, and the prompt log as if polling started then. Neither timestamp measures that boundary. In the 11 s synthetic scenario, adding just the observed 481.642 s baseline gives 641.642 s at 10 s polling and 577.642 s at 2 s polling, before real per-form overhead. These are sensitivity tests, not organizer benchmarks. [Offline reproduction](../../tests/a03/test_manual_timing.py)

**Action for the operator-helper owner and A15.** If the team needs more margin, evaluate a supported worker poll option in both official helpers with the same prompts, form schemas, timeouts, and evidence. Changing only structured weighing leaves seven confirmations on the default in the first-accept branch. A shorter interval increases service reads while waiting. Before adopting it, measure prompt readiness, submitted answer, resume response, pause return and next dispatch with paired form IDs and elapsed times within each process. For team-operated runs the first load, weighing and counterweight load contain 131.311 s of observed detection-to-submit time. Staging the balance, counterweight and scanner and having the operator ready addresses this part without changing the protocol. Scoring-script response timing remains an external dependency.

## Instrument ordering and safe preparation

- **Level 2.** The same sample must finish its 120 s mix at 800 rpm before weighing. The accepted masses must differ by at most 2 g before loading opposite positions. Each move-to/open, seating or removal confirmation, hands-clear gate and closure serves a physical purpose. The Hettich takes a nominal 60 s ramp + 120 s at 1000 × g + 60 s brake + 25 s coast. Preserve 2930 rpm, 104 mm radius validation, ramp/brake 9/9, cutoff 50, time-at-speed and returned standstill. A typed maintenance refusal from the actual start permits one acknowledged retry. An unknown outcome requires reconciliation. Reading requires the actual sample back, retracted carrier and all 96 measurements at 492 nm. [Protocol](../../challenges/level-2-spin-down.md) · [Device timing](../../DEVICES.md) · [Guarded helper](../../shared/src/shared/steps/hettich/_helpers.py)
- **Preparation that can overlap.** Pure settings construction and read-only device/configuration discovery on the assigned idle Hettich can run during the shake. An early configuration write would need exclusive device ownership, a verified idle state, cleanup on a balance stop and verification that the same configuration is still active at dispatch. The captured 265.503 s includes configuration and the full nominal 265 s cycle. Its 0.503 s excess is a comparison to nominal timing. The capture has no isolated duration for a configuration write. The first rotor positioning/open call took 10.925 s. Speculatively opening it during the shake or weighing would leave a door to reconcile on a balance or motion failure. Later openings require the prior operator or standstill gate. A clear, empty reader could be prepared during final rotor closure if both devices are guarded and the next prompt still follows both completions. The initial extension itself took **0.057 s** and the entire observed interval from last door closure completion through extension completion was **0.495 s**. These bounds do not justify adding a second device failure path to W03.
- **Level 1, W02 owners.** The genuine run took **302.148 s**, with 297.852 s of margin. Keep the 60 s mix at 500 rpm, transfer/barcode after release, and actual reader load, retract, 96-well acquisition, return and final retract. The longest observed delay was **136.352 s** from controller detection of the transfer/barcode prompt to submission. An empty-reader extension could overlap the shake if its failure and retraction on early termination were reconciled. This capture has no per-instrument spans to price that change. Prioritize prompt handling. [Capture](../../evidence/platform/level-1/d19de0a1-61d6-464c-b971-2e20c19fba30.json) · [Workflow](../../w02-wash-check/src/w02_wash_check/workflow.py)
- **Level 3, A14.** The mean-of-both-reads run took **265.640 s**, with 334.360 s of margin. Keep the 60 s mix at 600 rpm and the plate stationary in the retracted reader between the two 96-well reads. Read A completion to B dispatch took **120.221 s**, including **120.003 s** in the required wait. Initial empty carrier extension took **0.060 s**. Pure comparison and, on agreement, quantification could overlap physical return after read B. Only **0.312 s** elapsed from final retraction to terminal completion on this branch. Keep any disagreement choice separate from the hands-on unload prompt and preserve the original measurements. No material gain warrants an owner edit. [Capture](../../evidence/platform/level-3/284c8156-23b4-4280-adc2-397b3638ee56.json) · [Acquisition](../../w04-standard-curve/src/w04_standard_curve/phase_03_read.py)
- **Level 5, W06.** The genuine lid-repeat and spill-cleaning run took **76.784 s**, with 523.216 s of margin. Five workflow-side asked-to-answered spans total **70.625 s**, leaving **6.159 s** for everything else, including **3.110 s** of acquisition. The carrier stays retracted through lid confirmation. Retraction and acquisition follow loading and hands-clear confirmation. Final retraction follows confirmed removal and, after any spill, confirmed cleaning and drying. Each applicable repeat stays bounded at three. The second form depends on the first answer, and cleanup depends on the preceding physical action. Keep this single-reader sequence. [Capture](../../evidence/platform/level-5/f8acb75d-1fca-47d5-b3ae-41270bb074f9.json) · [Protocol](../../challenges/level-5-manual-read.md)

## Local verification

From the worktree root, using the existing locked interpreter:

```sh
w06-manual-read/.venv/bin/python -m pytest -q -s --color=no tests/a03/test_manual_timing.py
PYTHONPATH="$PWD:$PWD/w03-spin-down/src:$PWD/w06-manual-read/src" w06-manual-read/.venv/bin/python -m pytest -q --color=no --tb=short tests/a03/test_manual_timing.py tests/a14/test_spin_capture.py tests/a15/test_spin_receipt.py w03-spin-down/tests/test_spin_down.py w06-manual-read/tests
```

**4 passed** in the isolated benchmark and **67 passed** in the combined regression. Dependencies are the four committed captures and the locked local SDK environment. The diff comprises this handoff, `tests/a03/test_manual_timing.py` and `.brain/status/A03.json`. A01 can review the diff locally. A15 owns any future authorized timing capture.
