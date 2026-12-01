# Level 1: Wash check

> Friday, 21:40. The plate washer came back from service this afternoon. Before Lab 4 trusts it with Monday's
> validation plates, someone has to check that a washed plate reads clean. The service engineer left a coated,
> washed, empty plate on the bench with a note: "Should read blank. Mix it first, the buffer settles."

## Purpose

Check that a coated and washed 96-well plate reads as blank at 492 nm after a short mix.

## Devices

| Role | Device type |
|---|---|
| Shaker | BioShake 3000-T elm |
| Reader | Tecan Infinite 200 Pro |

Use the devices of these types in your device set. An operator moves the plate between the devices. There is
no robot arm.

## Materials

- 1 coated and washed 96-well plate, SBS format, with a barcode label.

## Procedure

1. Mix the plate on the shaker for 60 s at 500 rpm.
2. Move the plate to the reader. The operator enters the plate barcode.
3. Read the absorbance of all 96 wells at 492 nm.
4. Find the wells with an optical density above 0.005, and the mean optical density of the plate.
5. Give the plate back to the operator. At the end, the plate is with the operator and the reader's carrier is retracted.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode` | text | when the plate goes into the reader (the prompt to load the plate can carry the form) |

## Result

Log one line that starts with `RESULT ` followed by this JSON object:

```json
{
  "protocol": "L1",
  "plate": "<barcode>",
  "wavelength_nm": 492,
  "readings": {"A1": 0.0, "A2": 0.0007, "...": 0.0},
  "mean": 0.0,
  "above_threshold": ["H12", "..."],
  "passed": false
}
```

`readings` has all 96 wells. `passed` is true when no well is above 0.005.

## Workflow

Display name: `Level 1`.
