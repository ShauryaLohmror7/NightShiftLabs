# Level 4: Lights out

> Sunday, 23:00. The validation passed. On Monday the lab runs the assay on 40 plates, and nobody wants to
> carry plates all night. Lab 4 has a workcell: a PF400 robot arm on a rail, with a shaker, a VSpin centrifuge
> with a loader, and a reader along the rail. The service engineer taught the arm last week. Mara leaves a sketch of
> the bench and a note: "If it runs one plate without me, it runs forty."

## Purpose

Process 1 plate through the workcell with the robot arm: mix, spin, read, and put it back. The operator only
loads the workcell at the start and unloads it at the end, plus any step that no device can do.

## Devices

| Role | Device type |
|---|---|
| Robot arm | Brooks PreciseFlex 400 on a linear rail |
| Shaker | BioShake 3000-T elm |
| Centrifuge | Agilent VSpin with Access2 loader |
| Reader | Tecan Infinite 200 Pro |

## The bench

The stations stand along the rail in this order. Each station is a nest where the arm can put and pick a plate.

Seen from the rail, from left to right:

```
SBS 300 ─ HETTICH   VSPIN_LOADER   READER   BIOSHAKE   OUT_2  OUT_1  IN_2  IN_1   STX_TRANSFER ─ STX110
rail +500 mm  …………………………………………………………………………………………………………………………………………  rail −500 mm
```

Level 4 uses `IN_1`, `IN_2`, `BIOSHAKE`, `VSPIN_LOADER`, `READER`, `OUT_1`, and `OUT_2`.

The arm of your set has teach points for every station: `NEST`, `APPROACH`, `TRANSITION`, and `SAFE` (see
[DEVICES.md](../DEVICES.md), "The workcell"). Use them. Do not change or delete them. If your workflow needs
more points, add your own as `<TEAM_NAME>/<name>`. The organizers do not delete your teach points before the
scored run.

## Materials

- 1 developed ELISA plate (P1) with a barcode, at `IN_1`.
- 1 counterweight plate (CW), balanced to P1, at `IN_2`.

## Procedure

1. Mix P1 on the shaker for 60 s at 500 rpm.
2. Centrifuge P1 for 60 s at 1500 rpm in the VSpin, with CW as the counterweight. Either plate can use either
   bucket; the 2 plates are in opposite buckets.
3. Read P1 at 492 nm, all 96 wells.
4. Put P1 on `OUT_1` and CW on `OUT_2`.
5. Report where each plate was, and when.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode` | text | at the start, the barcode of P1 (the operator has already put P1 on `IN_1` and CW on `IN_2`) |

## Result

```json
{
  "protocol": "L4",
  "plate": "<barcode>",
  "history": [
    {"plate": "P1", "from": "IN_1", "to": "BIOSHAKE", "at": "2026-12-01T10:00:00Z"}
  ],
  "readings": {"A1": 0.0, "...": 0.0},
  "mean": 0.0
}
```

`history` has one entry for every move of every plate, in order. A move into or out of the centrifuge
buckets is a move to or from `VSPIN_BUCKET_1` or `VSPIN_BUCKET_2`.

## Workflow

Display name: `Level 4`.
