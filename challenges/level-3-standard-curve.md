# Level 3: Standard curve

> Saturday, 14:30. This is the plate that the validation report is about: a standard series and 30 samples
> in duplicate. Last month the reader's signal drifted between 2 reads of the same plate. Mara wants the plate
> read twice, and she wants to know when the 2 reads disagree before anyone trusts a number.

## Purpose

Quantify the antibody in 30 samples against a standard series, from 2 reads of the plate at 492 nm.

## Devices

| Role | Device type |
|---|---|
| Shaker | BioShake 3000-T elm |
| Reader | Tecan Infinite 200 Pro |

An operator moves the plate. There is no robot arm.

## Plate map

| Wells | Content |
|---|---|
| Column 1, A1 to H1 | Blanks |
| Rows A and B, columns 2 to 9 | Standards in duplicate (rows A and B hold the same standard). Column 2 is 10 ng/mL, column 3 is 20 ng/mL, and so on to column 9 at 80 ng/mL |
| Rows A and B, columns 10 to 12 | Empty |
| Rows C to H, columns 2 to 11 | Samples in duplicate, side by side: columns 2 and 3 hold S01 (row C) to S06 (row H), columns 4 and 5 hold S07 to S12, columns 6 and 7 hold S13 to S18, columns 8 and 9 hold S19 to S24, columns 10 and 11 hold S25 to S30 |
| Rows C to H, column 12 | Empty |

## Procedure

1. Mix the plate on the shaker for 60 s at 600 rpm.
2. Read A: read all 96 wells at 492 nm.
3. Leave the plate in the reader for 2 min. Read B: read all 96 wells again in the same way.
4. Compare the 2 reads on the 16 standard wells: the relative difference of each well is
   |A − B| / mean(A, B). If the mean of these 16 differences is above 5 %, the operator decides which read
   to use. Otherwise use the mean of both reads for each well.
5. Subtract the mean of the 8 blanks from every well.
6. Fit a straight line, optical density against concentration, through the 16 blank-corrected standard
   wells, by least squares.
7. For each sample, calculate the concentration of each of its 2 wells from the line, and their mean. Then
   calculate the coefficient of variation of the 2 wells in percent: sample standard deviation / mean × 100.
   A division by zero (a mean of 0 in step 4 or step 7) does not occur with the simulated reader. If it occurs
   on a real reader, report that value as `null`.
8. Flag each sample. `"below"`: its mean concentration is below 10 ng/mL. `"above"`: it is above 80 ng/mL.
   `"cv"`: its coefficient of variation is above 20 %. A sample can have several flags.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode` | text | when the plate goes into the reader |
| `read` | choice: `A` or `B` | only when the reads disagree (step 4) |

## Result

```json
{
  "protocol": "L3",
  "plate": "<barcode>",
  "raw": {"A": {"A1": 0.0, "...": 0.0}, "B": {"A1": 0.0, "...": 0.0}},
  "read_difference_pct": 0.0,
  "used": "mean",
  "blank": 0.0,
  "fit": {"slope": 0.0, "intercept": 0.0, "r2": 0.0},
  "samples": {"S01": {"conc_ng_ml": 0.0, "cv_pct": 0.0, "flags": []}, "...": {}}
}
```

`raw` has the 96 wells of each read. `read_difference_pct` is the mean of the 16 relative differences, in percent
(5.0 means 5 %). `used` is `"mean"`, `"A"`, or `"B"`. `samples` has S01 to S30.

## Workflow

Display name: `Level 3`.
