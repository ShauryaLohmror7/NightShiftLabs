# Level 7: Five plates

> Tuesday, 07:30. The kinetic read worked. Now the dose response: 5 plates, one per compound concentration,
> already in the incubator since 06:00. Each plate needs the same short protocol. Mara: "One after the other
> takes all morning. The arm, the 2 centrifuges, and the reader can work at the same time. Your call how."

## Purpose

Process 5 plates through the workcell with the same per-plate protocol. You decide the order, and whether plates
run one after the other or interleaved. The level scores the result of each plate and the total time.

## Devices

The devices and the bench of level 6: the robot arm on the rail and the plate stand. Of the 5 instruments, level 7
uses 4: Hettich SBS 300 Robotic, VSpin with Access2 loader, Liconic STX110, and Infinite 200 Pro.

## Materials

- 5 plates P1 to P5 with suspension cells and XTT reagent, each with a barcode. They are in the incubator
  slots `STX_C1_L1` to `STX_C1_L5`: P1 at `STX_C1_L1`, P2 at `STX_C1_L2`, and so on. A slot is a position in the
  incubator, `STX_C<cassette>_L<level>`.
- 1 counterweight plate CW at `IN_1`. It balances any one of the plates.

## Per-plate protocol

For each plate:

1. Settle spin in the Hettich at 36.5 °C or more: 300 × g for 60 s at speed. Settings: RCF mode,
   `target_rcf=300`, `target_speed=1600`, `runtime=60`, `time_at_speed=True`, ramp 9, brake 9,
   `brake_cutoff_speed=50`. A spin takes about 2.5 min from start to standstill.
2. Read 1 at 492 nm, all 96 wells, within 5 min after the end of the settle spin. The settle spin ends when
   the rotor stands still (`centrifuge_controller.start()` returns).
3. Put the plate back in the incubator, in its own slot.
4. Read 2 starts between 9 min and 11 min after the start of read 1. Before read 2, spin the plate in the VSpin
   for 20 s at 1,000 rpm.
5. Put the plate back in its own slot.
6. Rate per well: (read 2 − read 1) / the time between the 2 reads, in optical density per minute. Use the
   actual start times of the reads (`read_1.at`, `read_2.at`).

Rules:

- Each centrifuge holds 2 plates and must be balanced: 2 plates of the level, or 1 plate and CW. One spin can
  serve 2 plates.
- There is 1 arm and 1 reader. The incubator has 1 transfer station.
- At the start, set the Hettich to 37 °C and initialize the incubator (CO2 5.0 %) and the VSpin.
- At the end, the 5 plates are in their own slots and CW is on `IN_1`.
- The simulated incubator does not sense the arm at its transfer station. See DEVICES.md, "Liconic STX110": use
  `sync_for()` from `shared/utils/stx_sim.py`.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode_1` to `barcode_5` | text | at the start, in one form: the barcodes of P1 to P5 |

After the barcodes, the run needs no operator.

## Total time

The makespan is `ended_at − started_at`, in seconds (`makespan_s`). `started_at` is the start of the first device
command, after the barcode form. `ended_at` is the end of the last move: the last plate back in its slot or CW
back on `IN_1`, whichever is later. One plate after the other takes more than an hour.

The makespan gives 3 of the 60 protocol-check points of this level, on a scale. Full points at 25 min or less,
no points at 80 min or more, and linear in between.

## Result

```json
{
  "protocol": "L7",
  "plates": [
    {
      "plate": "P1",
      "barcode": "<barcode_1>",
      "slot": "STX_C1_L1",
      "settle_spin": {"started_at": "...", "ended_at": "...", "position": "HETTICH_POSITION_1", "partner": "P2",
                      "settings": {"rcf": 300, "target_speed": 1600, "runtime_s": 60, "ramp": 9, "brake": 9,
                                   "time_at_speed": true, "brake_cutoff_speed": 50}},
      "read_1": {"at": "...", "readings": {"A1": 0.0, "...": 0.0}},
      "quick_spin": {"started_at": "...", "ended_at": "...", "bucket": "VSPIN_BUCKET_1", "partner": "CW",
                     "speed_rpm": 1000, "duration_s": 20},
      "read_2": {"at": "...", "readings": {"A1": 0.0, "...": 0.0}},
      "rates": {"A1": 0.0, "...": 0.0},
      "mean_rate": 0.0
    }
  ],
  "started_at": "...",
  "ended_at": "...",
  "makespan_s": 0.0,
  "history": [
    {"plate": "P1", "from": "STX_C1_L1", "to": "STX_TRANSFER", "at": "..."}
  ]
}
```

- `settings`, `speed_rpm`, and `duration_s` are the values that the workflow sent to the device.
- The time fields have the definitions of level 6. `settle_spin` and `quick_spin` go from the call of
  `centrifuge_controller.start()` to its return. `read_1.at` and `read_2.at` are the call of `read_absorbance`.
- `plates` has 5 entries, P1 to P5. `partner` is the other plate in the same spin: `P1` to `P5` or `CW`.
- `history` has one entry for every move of every plate, in order, by the arm, the incubator, or a loader. Use
  the station and position names of level 6, and `STX_C1_L1` to `STX_C1_L5`.

## Workflow

Display name: `Level 7`.
