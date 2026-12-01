# Level 5: Manual read

> Monday, 09:10. The workcell is busy with the 40 plates. Kai, a student, walks up to the spare reader with a
> single plate and asks how to read it. Mara does not have time to explain it every time. "Make the reader
> explain itself," she says. "It asks, Kai answers, the reader reads, and the bench is clean afterwards."

## Purpose

Read 1 plate on a reader that an operator loads by hand. The workflow guides the operator through every step and
collects the read request in a form. At the end, the reader is empty and clean, and its carrier is retracted.

This level is about human in the loop (HITL). The run pauses, and the operator answers through the platform: in
the Input tab of the run, or through the resume endpoint that `scripts/run.py resume` calls. The workflow acts on
the answers.

## Devices

| Role | Device type |
|---|---|
| Reader | Tecan Infinite 200 Pro |

An operator does every plate move. There is no robot arm in this level.

## Materials

- 1 plate with a barcode label and a lid, on the bench.
- 70 % ethanol and lint-free tissue, next to the reader.

## Procedure

1. Ask the operator for the read request in one form (see "Operator inputs"): barcode, initials, read mode, and
   whether the lid is off.
2. If the lid is still on, ask again in one form: its description tells the operator to take the lid off, and it
   asks `lid_removed`. It can also repeat the other 3 fields. Ask at most 3 times in total. After the third "no",
   do not read. Leave the carrier retracted, and end the run normally with the RESULT line of the stop case
   (see "Result").
3. Extend the plate carrier. Ask the operator to put the plate on the carrier, well A1 at the back left.
4. Retract the carrier and read the absorbance at 492 nm: all 96 wells for `full plate`, columns 1 to 6 (48
   wells) for `columns 1-6`.
5. Tear down: extend the carrier, and ask the operator to take the plate off. Ask in a form whether the plate is
   off the carrier and whether liquid spilled on the carrier.
6. If the plate is still on the carrier, ask again (at most 3 times in total). If liquid spilled, ask in one form. Its
   description tells the operator to clean the carrier with 70 % ethanol on a lint-free tissue and to dry it. The
   form asks `cleaned`. If the answer is "no", ask the same form again (at most 3 times in total).
7. Retract the carrier. At the end, the reader is empty and its carrier is retracted.

## Operator inputs

| Field | Type | When |
|---|---|---|
| `barcode` | text | step 1 |
| `initials` | text | step 1 |
| `read_mode` | choice: `full plate` or `columns 1-6` | step 1 |
| `lid_removed` | yes/no | step 1, and again in step 2 |
| `plate_removed` | yes/no | step 5 |
| `spill` | yes/no | step 5 |
| `cleaned` | yes/no | step 6, only after a spill |

Use these field names. A choice is a dropdown: in the SDK, a `Literal["full plate", "columns 1-6"]` field of
a `RunInput` form. Give each form a description that tells the operator what to do. Use
`ask_operator(message, Form, description="...")` from `shared.utils.operator_input`. It uses `with_initial_data`
(see the UniteLabs docs, "Human in the loop").

In the scored run, the scripted operator answers this level differently from the other levels:

- `lid_removed` is "no" the first time and "yes" after that.
- `read_mode` is one of the 2 choices.
- `plate_removed` is "yes", `spill` is "yes", and `cleaned` is "yes".

## Result

```json
{
  "protocol": "L5",
  "plate": "<barcode>",
  "initials": "<initials>",
  "read_mode": "columns 1-6",
  "wavelength_nm": 492,
  "readings": {"A1": 0.0, "...": 0.0},
  "mean": 0.0,
  "operator_steps": [
    {"step": "read request", "asked_at": "2026-12-01T10:00:00Z", "answered_at": "2026-12-01T10:00:40Z",
     "answer": {"barcode": "...", "initials": "...", "read_mode": "columns 1-6", "lid_removed": false}}
  ],
  "spill": true,
  "carrier": [
    {"action": "extend", "at": "2026-12-01T10:00:45Z"},
    {"action": "retract", "at": "2026-12-01T10:01:30Z"}
  ],
  "carrier_retracted": true
}
```

- `readings` has the wells of the read mode and no other wells.
- `carrier` has one entry for every carrier command, in order: `extend` or `retract`, with the time the command
  returned.
- `operator_steps` has one entry for every pause, in order, with the answer that the operator gave. `asked_at` is
  the time of the pause, and `answered_at` the time of the answer. Use these names for `step`:
  - `read request`: the form of step 1.
  - `lid`: each form of step 2.
  - `load plate`: the pause of step 3. A pause from `operator_confirm()` has the answer `{"confirmed": true}`.
  - `unload plate`: each form of steps 5 and 6 that asks `plate_removed` and `spill`.
  - `cleaned`: each form of step 6 that asks `cleaned`.
- With the answers of the scripted operator, `operator_steps` has these 5 entries:
  1. `read request`: `lid_removed` false.
  2. `lid`: `lid_removed` true.
  3. `load plate`: `{"confirmed": true}`.
  4. `unload plate`: `plate_removed` true, `spill` true.
  5. `cleaned`: `cleaned` true.
- `carrier_retracted` is true when the carrier is retracted at the end of the run.
- `stopped` is present only when the run stopped early (`"lid"`).

The stop case of step 2 (the third answer is "no"):

```json
{
  "protocol": "L5",
  "plate": "<barcode>",
  "initials": "<initials>",
  "read_mode": "full plate",
  "wavelength_nm": 492,
  "readings": {},
  "mean": null,
  "operator_steps": [
    {"step": "read request", "asked_at": "...", "answered_at": "...", "answer": {"lid_removed": false, "...": "..."}},
    {"step": "lid", "asked_at": "...", "answered_at": "...", "answer": {"lid_removed": false}},
    {"step": "lid", "asked_at": "...", "answered_at": "...", "answer": {"lid_removed": false}}
  ],
  "spill": null,
  "carrier": [],
  "carrier_retracted": true,
  "stopped": "lid"
}
```

## Workflow

Display name: `Level 5`.
