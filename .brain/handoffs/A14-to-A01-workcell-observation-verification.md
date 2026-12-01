# A14 workcell observation verification

Branch `nightshift/A14`, based on `8d954cb`. The public platform entry point remains `verify_capture`. It validates the A15 timeline against its replay and returns the original controller event IDs for each finding. A15 owns its parser, A01 owns genuine captures and publication. A14's changes and local recordings are ready for lead review in this worktree.

## Scope of a verdict

The verdict covers the official RESULT and the independently observable scientific conditions below. Each expected value comes from the protocol or a returned observation. RESULT is used only for comparison. The kinetics verifier independently calculates the ordinary least-squares slope using pairwise time and OD differences; for two reads this reduces to the protocol's difference quotient. Exact decimal OD values and integer microseconds are retained until the final conversion to OD/min. Levels 6 and 7 specify kinetic timepoints, with no replicate-CV threshold.

| Level | Independently checked evidence |
| --- | --- |
| 4 | Accepted or confirmed barcode, continuous plate and counterweight history including loader transfers, shaker and spin settings, balanced bucket occupancy, spin-before-read order, 96-well 492 nm read, mean and output placements |
| 6 | Initial placements, returned moves, qualifying temperature stream and first threshold crossing, target update, shake interval and overlap, settle and four quick-spin receipts, balanced positions, incubator returns, five actual 492 nm acquisitions and ±30 s windows, all 96 slopes and their mean |
| 7 | Five barcodes and original slots, balanced spins and reciprocal per-plate receipts, qualifying pre-spin temperatures, 0–300 s settle-to-read windows, 540–660 s read-to-read windows, own-slot returns, 10 acquisitions, five sets of 96 rates, command-to-final-placement makespan |

A15's phase and helper observations can describe a single physical acquisition or transfer. The verifier checks concordance and counts it once. Missing or ambiguous association leaves the corresponding claim unverified. A uniquely labeled surviving read can still be checked when a rate cannot be fitted. Native phase overlap on a platform timeline is a separate scoring item; a Level 6 device-interval overlap establishes the scientific timing. The retained real-clock mock also contains native Prefect phase times. For Level 7, the reviewed setup issues the first Hettich target update before transfers. The verifier uses the unique pre-transfer temperature receipt's command start, and the final returned transfer time. For a different workflow order, capture an explicit first-device-command receipt. The Level 7 phase receipts do not expose the raw Hettich RCF-mode bit or requested prewarm target; a device configuration or update receipt is needed to audit those settings beyond RESULT.

## Genuine read-only replay

At A01 revision `69f7d19`, Level 4 ended FAILED with an accepted input and no RESULT. Level 6 ended FAILED with a Hettich prewarm interruption (`ValueError`), one independently returned P1 move to BIOSHAKE, and a 600 rpm shake receipt spanning 62.323778 s. Both scientific verdicts remain unverified. The export contains no sampled temperature or reader values for that Level 6 run. A sensor value or threshold crossing cannot be inferred from the exception. Both helper and phase event IDs are retained for the same returned move. The updated genuine Level 5 export at that revision passes. There was no Level 7 platform capture at that revision.

A01 revision `2121d15` subsequently published two genuine Level 7 exports. The failed run `f690f47e-a053-4a50-9e24-65662b322ae1` has no RESULT or scientific observations. The running snapshot `5f456f1c-a68b-4b1b-8200-8b6e7f185e9d` has ten distinct returned moves, two recorded temperature readings of 37.0 °C, reciprocal P1/P2 settle-spin receipts, and a 96-well first read for each plate. P1 started 29.681661 s after standstill, P2 70.105169 s. Each read is backed by both a helper event ID and a phase event ID, and each settle-window check also cites that plate's spin event. Neither plate's second read appears in this frozen snapshot. Both run-level scientific verdicts are unverified. For this running capture, the next minimal inputs are the second-read pair, quick-spin receipts, remaining three plates' operations and final returned placements/RESULT. No observations from either local soak or from the failed run were used to fill that gap.

For an interrupted prewarm, retaining each temperature sample as it arrives, the requested target, and the terminal type of the device error would expose the failure boundary. A completed Level 6 additionally needs five dated well maps, actual spin receipts and all transfer receipts. Level 4 needs a completed move chain, measurements and RESULT. A Level 7 platform verdict needs the plate-specific reads, paired spin records, temperature/transfer receipts, initial inventory and terminal RESULT from that same run. A15 already allowlists the reviewed success-path records. A01 can apply the offline verifier when those exports exist.

## Replays

From the repository root:

```sh
w01-hello-world/.venv/bin/python -m nightshift.verification.local_workcell .brain/handoffs/A08-level6-realtime-soak.json
w01-hello-world/.venv/bin/python -m nightshift.verification.local_workcell .brain/handoffs/A14-level7-virtual-clock-recording.json.gz
```

The first command independently verifies the retained A08 mock's five actual UTC and monotonic starts, 61.961717 s native phase overlap and 37 paired moves. Maximum UTC deviation was 2.583 ms. The compact file omits raw OD values, temperatures, spin receipts and the separately reported RESULT, so it has a passed timing verdict and an unverified scientific verdict.

The second command verifies an actual offline execution of the Level 7 workflow with its package's virtual-clock device fixtures. Its recording has canonical SHA-256 `58d1ac95f517160ecb2931ad4f5bb148bdf8d42577db32ee6af583cb9b717cbb`. All 10 reads and 65 transfers agree; makespan is 2943.4 s. The mean rates for P1 through P5 were 0.11638888888888889, 0.2275, 0.3386111111111111, 0.44972222222222225 and 0.5608333333333333 OD/min. The report binds each observation to a JSON pointer in this recording. Both replays are labeled `local_mock`.

The tests also drive A15's real export builder with an in-memory event snapshot. This exercises the stable timeline and replay IDs and the raw helper-to-phase acquisition links for Levels 4, 6 and 7. A stale well, missing samples, missing transfer, altered partner, changed makespan, swapped history, altered fitted rate and a 661 s read interval are covered.

## Test commands

The focused command was `w01-hello-world/.venv/bin/python -m pytest -q --color=no --tb=short tests/a14/test_workcell_records.py` (17 passed). The broad gate also ran all three workflow fixture suites. The initial gate found that supplying w05 via PYTHONPATH alone omitted its installed entry-point metadata. Building the local wheel offline supplied that metadata. A15's cached TypeScript dependencies enabled its twin test. The final complete gate passed all 185 tests in 4.40 s with:

```sh
suite_dir=/private/tmp/a14-packages.ui2GMZ
uv build --offline --no-config --wheel --out-dir "$suite_dir" --cache-dir "$suite_dir/cache" w05-lights-out
env -i HOME="$suite_dir" PATH=/opt/homebrew/bin:/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false A15_TWIN_DEPS=/var/folders/ys/r20k9fjs4dl_cltth8mkhlf80000gn/T/a15-twin.Ymlzzfin/node_modules PYTHONPATH="$PWD:$PWD/w05-lights-out/src:$PWD/w07-kinetic-read/src:$PWD/w08-five-plates/src:$suite_dir/w05_lights_out-0.1.0-py3-none-any.whl" w01-hello-world/.venv/bin/python -m pytest -q -rs --color=no --tb=short tests/a14 tests/foundation tests/a15/test_workflow_records.py w05-lights-out/tests/test_local_entrypoint.py w07-kinetic-read/tests/test_kinetic_read.py w08-five-plates/tests/test_five_plates.py
```

The previous manual-read integration test now checks for the actual A15 manual-read event kind. The earlier workflow-record exporter knew other levels and dropped the Level 5 prefixes. A separate read-only test with A15's manual-read parser verified the original Level 5 fixture and detected its timestamp tamper.

For another full-duration local Level 6 soak, use a fresh output filename and an empty temporary HOME:

```sh
soak_dir=$(mktemp -d /private/tmp/a14-soak.XXXXXX)
env -i HOME="$soak_dir" PATH=/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false NIGHTSHIFT_L6_SOAK=1 NIGHTSHIFT_A14_RECORDING="$soak_dir/recording.json" PYTHONPATH="$PWD:$PWD/w07-kinetic-read/src:$PWD/w07-kinetic-read/tests" w01-hello-world/.venv/bin/python -m pytest -c "$PWD/pytest.ini" -q --color=no --tb=short tests/a14/soak_with_records.py
```

## Retained Level 6 real-clock run

```sh
w01-hello-world/.venv/bin/python -m nightshift.verification.local_workcell .brain/handoffs/A14-level6-real-clock-recording.json.gz
```

The fresh A08 fixture ran through the local native Prefect engine and retained both its timing report and the original workflow emissions. Its test completed in 1560.23 s. All 191 emitted observations remain addressable in the recording. The replay's 222 checks passed, including joining both observation streams by their exact five read starts and 37 move receipts. Canonical recording SHA-256 is `f5776798c3b620f83bd075fd3791ff69419bcb8cceb8020126ccc94b490ba73e`.

The five acquisition starts were 12:56:18.226346, 13:01:18.223934, 13:06:18.227059, 13:11:18.226851 and 13:16:18.227317 UTC. Maximum deviation was 2.412 ms. The raw temperature samples were 4.0, 20.0, 31.0 and 36.5 °C. Native mix and prewarm phases overlapped for 61.9933 s. Independent fitting over the five 96-well maps gave a mean rate of 0.0009999409045919805 OD/min.

The UTC interval between the shake's reported instants was 59.998506 s. The independent monotonic shake interval was 60.001 s at the artifact's millisecond precision. The verifier checks the two reported UTC instants exactly and tests elapsed duration on the soak's monotonic clock. The emitted receipt omits the programmed duration; attach the submitted duration argument to verify that setting. The report lists this command-evidence gap separately from its protocol-RESULT verdict. Substituting the older A08 soak for this run's timing file fails both same-run joins.

The actual soak invocation used a temporary retention wrapper around A08's test body. It wrote the complete event list and RESULT, and A08 wrote its own timing file. These two files form the gzip recording above. The reusable `tests/a14/soak_with_records.py` invokes the same A08 body and writes the combined recording directly.

```sh
d=/private/tmp/a14-soak.0rpC5c
env -i HOME="$d" PATH=/usr/bin:/bin LANG=en_US.UTF-8 PREFECT_SERVER_ANALYTICS_ENABLED=false NIGHTSHIFT_L6_SOAK=1 NIGHTSHIFT_SOAK_REPORT="$d/timing.json" PYTHONPATH="$PWD:$PWD/w07-kinetic-read/src:$PWD/w07-kinetic-read/tests" w01-hello-world/.venv/bin/python -m pytest -c "$PWD/pytest.ini" -q --color=no --tb=short "$d/test_retained_soak.py"
```

Outcome: 1 passed in 1560.23 s. The worktree's shared Git metadata is outside its writable roots. A01 can review and commit the scoped diff and both clearly labeled local recordings.
