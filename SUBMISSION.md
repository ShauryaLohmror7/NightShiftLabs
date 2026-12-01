# Submission: team-pipette

Device set: sim-1

Times use UTC. The levels table identifies completed team runs. Timed-session evidence is pending.

## Levels

| Level | Workflow slug | ID of a completed run |
|---|---|---|
| 1 | w02-wash-check | d19de0a1-61d6-464c-b971-2e20c19fba30 |
| 2 | w03-spin-down | 1c2a016f-1b7e-45af-b524-b15af25438e6 |
| 3 | w04-standard-curve | 284c8156-23b4-4280-adc2-397b3638ee56 |
| 4 | w05-lights-out | 2e22af9f-e7af-41b1-97e4-802157456975 |
| 5 | w06-manual-read | f8acb75d-1fca-47d5-b3ae-41270bb074f9 |
| 6 | w07-kinetic-read | 8aacb6b1-2c35-428a-976d-113c53d72c50 |
| 7 | w08-five-plates | 5f456f1c-a68b-4b1b-8200-8b6e7f185e9d |
| 8 | | |

## Timed runs

| Level | Platform run ID | Started (UTC) | Files |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |
| 6 | | | |
| 7 | | | |
| 8 | | | |

## Agent

The repository includes workflow authoring instructions in `AGENTS.md`, event protocols in `challenges/`, team instructions in `nightshift_launch/`, application code in `nightshift/`, and reusable workflow components in `shared/`. The lead will record the selected timed session’s model, tool and launch command here when the receipts are available.

## Optional challenge

NIGHTSHIFT lets a scientist submit a protocol, inspect a versioned plan and review local fault checks. The Evidence desk can replay a reviewed event recording with its original source and sequence. The local demonstration and reproduction commands are in the [delivery runbook](web/e2e/README.md).

## Notes for the judges

The Level 1 platform run completed at 12:13:20.204 UTC. The wash check failed, with 40 of 96 measured wells above 0.005 OD. A14 independently verified the reported mean OD (0.0040750706375378394), above-threshold wells and failed wash criterion against the reader data. The local carrier example is a separate synthetic recording. [Level 1 platform capture](evidence/platform/level-1/d19de0a1-61d6-464c-b971-2e20c19fba30.json)

The Level 2 platform run completed at 12:26:54.716 UTC. Its scientific verdict remains unverified because the capture lacks the run-specific centrifuge settings. [Level 2 platform capture](evidence/platform/level-2/1c2a016f-1b7e-45af-b524-b15af25438e6.json) · [Verification record](evidence/development/level-2/verification.json)

The Level 3 standard curve completed with two 96-well reads. Independent verification passed for the calibration and the 30 sample estimates. [Level 3 platform capture](evidence/platform/level-3/284c8156-23b4-4280-adc2-397b3638ee56.json) · [Verification record](evidence/development/level-3/verification.json)

The Level 5 manual read completed with 48 measured wells and five accepted operator responses. A14 verified the result after A15 recovered the original workflow audit timestamps. [Level 5 platform capture](evidence/platform/level-5/f8acb75d-1fca-47d5-b3ae-41270bb074f9.json) · [Verification record](evidence/development/level-5/verification.json)

The Level 7 run returned all five plates to their original incubator slots and CW to IN_1. It recorded ten 96-well reads, 65 transfers and a makespan of 2,628.648313 seconds. Independent verification passed 146 checks. The command telemetry has two gaps covering the 37 °C target submission and the settle spins’ RCF mode bit. [Level 7 platform capture](evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json) · [Verification record](evidence/development/level-7/verification.json)

The Level 6 platform run recorded five 96-well acquisitions, 96 rates and 37 transfers. The public evidence confirms the five-minute windows. Independent verification found that the already-warm Hettich reached temperature before shaking began. [Level 6 platform capture](evidence/platform/level-6/8aacb6b1-2c35-428a-976d-113c53d72c50.json) · [Verification record](evidence/development/level-6/verification.json)

The Level 4 run returned P1 to OUT_1 and CW to OUT_2. It recorded 96 wells and passed all 15 independent checks in 5 minutes 51 seconds of platform time. [Level 4 platform capture](evidence/platform/level-4/2e22af9f-e7af-41b1-97e4-802157456975.json)
