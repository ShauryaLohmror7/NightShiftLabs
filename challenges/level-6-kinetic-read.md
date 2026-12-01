# Level 6: Kinetic read

> Monday, 13:00. The candidate goes into a cell assay. Mara seeds suspension cells in a plate, adds the XTT
> reagent, and puts the plate on the input nest. Living cells turn XTT orange, and the speed of that change is
> what she wants: "Read it 5 times while it sits in the incubator. Keep the cells at 37 °C the whole time. I need
> a rate for every well, not 5 snapshots."

## Purpose

Process 1 plate through the whole workcell (the arm, the plate stand, and all 5 instruments) and read it 5 times
at fixed intervals. Between the reads the plate
stays in the incubator. Two devices work at the same time at the start.

## Devices

| Role | Device type |
|---|---|
| Robot arm | Brooks PreciseFlex 400 on a linear rail |
| Shaker | BioShake 3000-T elm |
| Centrifuge (temperature control) | Hettich SBS 300 Robotic |
| Centrifuge (quick spin) | Agilent VSpin with Access2 loader |
| Incubator | Liconic STX110 |
| Reader | Tecan Infinite 200 Pro |

## The bench

The stations stand along the rail. The arm has teach points for each station (see DEVICES.md, "The workcell").

Seen from the rail, from left to right:

```
SBS 300 ─ HETTICH   VSPIN_LOADER   READER   BIOSHAKE   OUT_2  OUT_1  IN_2  IN_1   STX_TRANSFER ─ STX110
rail +500 mm  …………………………………………………………………………………………………………………………………………  rail −500 mm
```

Plate positions inside devices have these names: `STX_C1_L1` (incubator cassette 1, level 1),
`HETTICH_POSITION_1` and `HETTICH_POSITION_2` (rotor positions), `VSPIN_BUCKET_1` and `VSPIN_BUCKET_2`.

## Materials

- 1 plate P1 with suspension cells and XTT reagent, with a barcode, at `IN_1`.
- 1 counterweight plate CW, balanced to P1, at `IN_2`.

## Procedure

1. Initialize the incubator and set its CO2 to 5.0 %. Initialize the VSpin. The incubator holds 37 °C by itself.
2. Mix and pre-warm at the same time, in 2 phases that run in parallel:
   - Mix: move P1 to the shaker, and mix it for 60 s at 600 rpm.
   - Pre-warm: set the Hettich to 37 °C, and follow its current temperature until it is at least 36.5 °C. Record
     each value that the device reports, with its time.

   The 2 phases must overlap in time. The scoring reads the run timeline: a mix and a pre-warm that run one after
   the other, or in the same step, do not count as parallel.
3. Settle spin: P1 in `HETTICH_POSITION_1`, CW in `HETTICH_POSITION_2`. Spin at 300 × g for 60 s at speed.
   Settings: RCF mode, `target_rcf=300`, `target_speed=1600`, `runtime=60`, `time_at_speed=True`, ramp 9, brake 9,
   `brake_cutoff_speed=50`. Start the spin only when the Hettich is
   at 36.5 °C or more. The spin takes about 2.5 min from start to standstill.
4. Read 1: read P1 at 492 nm, all 96 wells. T0 is the start time of read 1.
5. Put P1 in the incubator at `STX_C1_L1`. The simulated incubator does not sense the arm at its transfer station: see DEVICES.md,
   "Liconic STX110".
6. Reads 2 to 5 start at T0 + 5, 10, 15, and 20 min, each within 30 s of its target time. For each read: take
   P1 out of the incubator. Spin it in the VSpin for 20 s at 1,000 rpm, with CW in the other bucket. Read it at
   492 nm (all 96 wells). Put it back in the incubator (not after read 5). Where CW waits between the quick
   spins is your choice (for example in its VSpin bucket); record each of its moves in `history`.
7. After read 5, put P1 on `OUT_1` and CW on `OUT_2`.
8. For each well, calculate the rate: the least-squares slope of the optical density against the time in minutes
   since T0, over the 5 reads. Use the actual start times of the reads (`reads[].at`), not the target times.
   Report the mean rate of all 96 wells.

The real assay reads every hour. The event uses 5 minutes, so that a run takes about 30 minutes.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode` | text | at the start, the barcode of P1 |

After the barcode, the run needs no operator.

## Result

```json
{
  "protocol": "L6",
  "plate": "<barcode>",
  "prewarm": {
    "started_at": "2026-12-01T13:00:05Z",
    "reached_at": "2026-12-01T13:01:20Z",
    "temperatures": [{"at": "2026-12-01T13:00:06Z", "celsius": 5.0}]
  },
  "mix": {"started_at": "2026-12-01T13:00:10Z", "ended_at": "2026-12-01T13:01:10Z", "speed_rpm": 600},
  "settle_spin": {"started_at": "2026-12-01T13:01:40Z", "ended_at": "2026-12-01T13:04:06Z",
                  "settings": {"rcf": 300, "target_speed": 1600, "runtime_s": 60, "ramp": 9, "brake": 9,
                               "time_at_speed": true, "brake_cutoff_speed": 50}},
  "reads": [
    {"read": 1, "at": "2026-12-01T13:05:00Z", "readings": {"A1": 0.0, "...": 0.0}},
    {"read": 2, "at": "2026-12-01T13:10:00Z", "readings": {"A1": 0.0, "...": 0.0},
     "quick_spin": {"started_at": "2026-12-01T13:09:05Z", "ended_at": "2026-12-01T13:09:35Z",
                    "speed_rpm": 1000, "duration_s": 20}}
  ],
  "rates": {"A1": 0.0, "...": 0.0},
  "mean_rate": 0.0,
  "history": [
    {"plate": "P1", "from": "IN_1", "to": "BIOSHAKE", "at": "2026-12-01T13:00:08Z"},
    {"plate": "CW", "from": "IN_2", "to": "HETTICH_POSITION_2", "at": "2026-12-01T13:01:20Z"},
    {"plate": "P1", "from": "BIOSHAKE", "to": "HETTICH_POSITION_1", "at": "2026-12-01T13:01:35Z"},
    {"plate": "P1", "from": "HETTICH_POSITION_1", "to": "READER", "at": "2026-12-01T13:04:40Z"},
    {"plate": "P1", "from": "READER", "to": "STX_TRANSFER", "at": "2026-12-01T13:05:20Z"},
    {"plate": "P1", "from": "STX_TRANSFER", "to": "STX_C1_L1", "at": "2026-12-01T13:05:21Z"},
    {"plate": "CW", "from": "HETTICH_POSITION_2", "to": "VSPIN_LOADER", "at": "2026-12-01T13:05:45Z"},
    {"plate": "CW", "from": "VSPIN_LOADER", "to": "VSPIN_BUCKET_2", "at": "2026-12-01T13:06:00Z"},
    {"plate": "P1", "from": "STX_C1_L1", "to": "STX_TRANSFER", "at": "2026-12-01T13:08:40Z"},
    {"plate": "P1", "from": "STX_TRANSFER", "to": "VSPIN_LOADER", "at": "2026-12-01T13:08:50Z"},
    {"plate": "P1", "from": "VSPIN_LOADER", "to": "VSPIN_BUCKET_1", "at": "2026-12-01T13:09:04Z"}
  ]
}
```

The time fields:

- `prewarm.started_at`: the call of `temperature_controller.update(target=37.0)`. `reached_at`: the time of the
  first reported value of 36.5 °C or more. `temperatures`: each reported value, with the time it arrived.
- `mix`: from the call of `start_for_time` to its return (the shake only, not the clamp or the arm).
- `settle_spin`: from the call of `centrifuge_controller.start()` to its return, when the rotor stands still.
- `quick_spin`: from the call of the VSpin `centrifuge_controller.start()` to its return (not `load` and
  `unload`).
- `reads[].at`: the call of `read_absorbance`.

- `reads` has 5 entries. `at` is the start time of the read. Reads 2 to 5 have the `quick_spin` before them.
- `settings` and `speed_rpm` are the values that the workflow sent to the device.
- `rates` is in optical density per minute.
- `history` has one entry for every move of every plate, in order, by the arm, the incubator, or a loader (for
  example `STX_TRANSFER` to `STX_C1_L1`). Use the station and position names above. The arm puts a plate
  directly into a Hettich rotor position: the entry goes to `HETTICH_POSITION_n`, and there is no entry with
  `HETTICH`. `READER` is the extended carrier: a carrier extend or retract is not a move.

## Workflow

Display name: `Level 6`.
