# A07 to A01 and A15 — failed local Level 7 soak

**Original verdict: FAILED, pytest exit 1.** The in-process fixture completed 65 placements and 65 matching acknowledgements, 10 reads, 6 balanced spins and all 14 native Prefect flows. The final transfer occurred at fixture elapsed 2962.378954 s. RESULT measured 2944.779760 s from first instrument command through final placement. Pytest reported 2967.14 s. The assertion stopped on P2. [Failure receipt](A07-L7-failed-soak-20261201T124723Z.json) · [Raw RESULT, byte-exact gzip](A07-L7-failed-soak-20261201T124723Z-result.json.gz)

| Plate | Standstill to first read, s | RESULT UTC spacing, s | Journal monotonic spacing, s | RESULT UTC minus monotonic, ms |
| --- | ---: | ---: | ---: | ---: |
| P1 | 48.100940 | 540.089776 | 540.023030 | +66.746 |
| P2 | 127.714927 | 540.003369 | 539.935837 | +67.532 |
| P3 | 48.105935 | 540.008744 | 540.118194 | −109.450 |
| P4 | 127.726600 | 540.008841 | 540.119596 | −110.755 |
| P5 | 48.132644 | 540.002536 | 540.023368 | −20.832 |

## What the clocks measured

The reader helper timestamped the acquisition with UTC after service resolution and immediately before calling the fixture reader. On entry, the fixture identified the reader occupant, sampled UTC and monotonic for its assertion, then sampled both again for the journal. Both P2 journal UTC samples were 10 microseconds after the corresponding helper timestamps. The journal's P2 monotonic interval was 539.9358369167894 s. The printed in-memory assertion used 539.9358372082934 s, a difference of 0.292 microseconds. The fixture reader's seven-second treatment occurs after these samples.

Across P2's window the host UTC advanced 67.532 ms more than monotonic. The journal localizes an 85.749 ms increase in UTC relative to monotonic between the 13:02:19.318270 UTC transfer completion and the 13:03:07.229650 UTC P1 read. Smaller changes of the opposite sign account for the net interval. The observed microsecond sampling offsets cannot explain P2's 64.163 ms shortfall below 540 s. The specific cause of the clock adjustment cannot be determined from the saved evidence.

## Independent secondary check — protocol RESULT only

The existing A14 offline verifier returned **146 passed** on the saved local observations and raw RESULT. This covers the five UTC windows and scientific results. Its report identifies two command-evidence gaps: the submitted 37 °C target/readback and the submitted RCF mode bit/readback for each settle spin. This check has no monotonic acceptance assertion. Its input labels the original pytest verdict as failed. Reproduce from the worker root:

```sh
w01-hello-world/.venv/bin/python -m nightshift.verification.local_workcell .brain/handoffs/A07-L7-secondary-protocol-recording.json.gz
```

## Candidate and disposition

Working diff on `nightshift/A07`, base `f0b93d1`. The two-line scheduling decision uses 541 s as the second-read target and retains the inclusive [540, 660] s checks on the actual acquisition and the observed-time rate calculation. This leaves 119 s from the target to the latest allowed read. It protects against the observed relative clock movement. Large clock adjustments or sufficiently late commands can still miss the window.

The deterministic test models the **net** observed shift of 67.532 ms and 3.369 ms post-target slack. It executes the five-plate path. The original source reproduced P2's 540.003369 s UTC and 539.935837 s elapsed. The candidate produced 541.003369 s UTC and 540.935837 s elapsed. The virtual makespan increased from 2943.403369 to 2946.403369 s. Future soak fixtures persist the exact sample pair used by pytest. The original fixture, logs, status and raw measurements remain identifiable by their hashes.

A15's existing genuine run uses its deployed schedule and may produce valid UTC intervals at the lower edge. Its observed UTC read starts and scientific output determine protocol agreement. The local monotonic failure supplies no evidence about physical elapsed time or the outcome on A15's host. No live actions or repeated wall-clock soak were taken. A01 can review the candidate for a subsequent scheduled run.

## Reproduction and changed paths

Run from the worktree root. The following expected failure runs the targeted test against a temporary copy of the pre-candidate source:

```sh
baseline=$(mktemp -d /tmp/A07-L7-original.XXXXXX)
git archive f0b93d1 w08-five-plates/src | tar -xf - -C "$baseline"
PYTHONPATH="$baseline/w08-five-plates/src:shared/src" w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no w08-five-plates/tests/test_read_spacing.py::test_second_read_survives_observed_clock_difference
```

Observed exit 1, `assert 540 <= 539.935837`. For the candidate:

```sh
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no w08-five-plates/tests/test_read_spacing.py
PYTHONPATH=w08-five-plates/src:shared/src w01-hello-world/.venv/bin/python -m pytest -q --tb=line --show-capture=no --color=no w08-five-plates/tests tests/a07 tests/a08 tests/a14 tests/foundation
```

Both focused tests passed. The integrated command passed 322 tests in 5.05 s. The receipt's six source artifact hashes matched after verification.

The candidate changes are under `w08-five-plates/src/w08_five_plates/{acquisition,phase_05_second_reads}.py`. Test changes are under `w08-five-plates/tests/{test_read_spacing,test_five_plates,soak_five_plates}.py`. The receipt, raw RESULT, independent replay input and this note are in A07-owned handoffs. The original private fixture directory is `w08-five-plates/tests/soak-artifacts/20261201T124723Z-17881/`.
