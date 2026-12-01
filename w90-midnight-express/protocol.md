# Midnight Express — Autonomous Quality Control

Friday, 23:58. The laboratory is about to close. Mara has one reference plate left to check before Monday’s experiments. She leaves it on the input station with a note: “Give it a quick mix, check the optical readings, and sort it according to the results. I’ll review the report in the morning.”

## Materials

One barcoded 96-well reference plate, P1, initially at IN_1. OUT_1 and OUT_2 are empty.

## Devices

The assigned PF400 on its linear rail, BioShake 3000-T elm and Infinite 200 Pro. The shaker and reader are available.

## Operator inputs

One initial form, before any movement, collects `barcode` (nonblank text) and `initial_setup_confirmed` (boolean). Confirm the barcode belongs to P1 at IN_1, the destinations are empty, the shaker is idle with its clamp released, the reader carrier is retracted, and the PF400 is at HOME with an empty gripper and a clear workcell.

## Procedure

1. Confirm the initial workcell state and obtain the sample barcode.
2. Transfer P1 from IN_1 to BIOSHAKE.
3. Mix the plate for 3 seconds at 500 rpm.
4. Transfer P1 from the shaker to the reader.
5. Measure the absorbance of wells A2 and H11 at 492 nm.
6. Calculate the mean optical density of the two measurements.
7. Classify the plate as ACCEPTED if neither reading exceeds 0.005 OD. Otherwise classify it as REVIEW_REQUIRED.
8. If accepted, transfer P1 to OUT_1. Otherwise, transfer P1 to OUT_2.
9. Leave the reader carrier retracted, the shaker idle and the robot in a documented safe state.
10. Report the measurements, classification, final plate location and timestamped transfer history.

Secure the clamp before mixing and release it after the timed shake returns. Extend the reader carrier for loading and unloading and retract it for measurement. A read failure, missing well or invalid absorbance withholds sorting and requests operator attention. Keep P1 in the reader when the read is invalid. An uncertain transfer requires reconciliation before further movement. The successful path needs only the initial form.

## Result

Log one RESULT JSON record after the final placement and cleanup. The following example illustrates the output shape. Its placeholders and zero values are examples. Supply the returned well readings, barcode, actual classification, confirmed destination, all three UTC placement receipts and elapsed workflow time including the setup wait.

```json
{
  "protocol": "Midnight Express",
  "plate": "<barcode>",
  "readings": {"A2": 0.0, "H11": 0.0},
  "mean_od": 0.0,
  "classification": "<ACCEPTED or REVIEW_REQUIRED>",
  "final_station": "<OUT_1 or OUT_2>",
  "history": [{"plate": "P1", "from": "IN_1", "to": "BIOSHAKE", "at": "<UTC timestamp>"}],
  "elapsed_seconds": 0.0
}
```
