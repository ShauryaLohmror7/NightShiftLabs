# Device reference

The devices of your set are simulated connectors on the UniteLabs platform. This page gives the commands that a
workflow needs, and the rules that each simulation enforces or does not enforce. The source is the connector
code of each device and the UniteLabs SDK 0.23 in this repository.

## How the SDK exposes a device

`await Client().get_service(service_id)` gives a service object. Each SiLA feature is an attribute in snake case.
Each command is a method of that attribute:

```python
from unitelabs.sdk import Client

from shared.devices import check_device, current_device_set

n = current_device_set().split("-")[1]  # "sim-3" -> "3": local runs read .env, deployed runs read the bundle
shaker = await Client().get_service(check_device(f"BioShake 3000-T elm - Sim {n}"))
await shaker.clamp_controller.secure()
await shaker.shaker_controller.start_for_time(speed=500, acceleration=5, duration=60)
```

- Names are the SiLA display names in snake case: "Start For Time" is `start_for_time`.
- An unobservable property is `get_<name>()`. An observable property is `subscribe_<name>()` and gives a stream.
- Give every parameter. The SDK raises `ParameterError` for a missing one, also if the connector has a default.
- An observable command returns when the device has finished. A structure comes back as a `dict` with the SiLA
  identifiers as keys, for example `"Absorbances"`.
- To list the commands of a feature: `list((await service.shaker_controller).actions)`.

## Display names

The devices of set `sim-N` have these display names on the platform. `<N>` is your set number. Build the names
from `DEVICE_SET` (`shared.devices.current_device_set()`): `scripts/deploy.py` refuses code that has a
literal name of another set, such as `"... - Sim 1"` in a `sim-2` team.

| Device type | Display name |
|---|---|
| Brooks PreciseFlex 400 on a rail | `PF400 750 mm, extended reach, on rail - Sim <N>` |
| QInstruments BioShake 3000-T elm | `BioShake 3000-T elm - Sim <N>` |
| Tecan Infinite 200 Pro | `Infinite 200 Pro - Sim <N>` |
| Hettich SBS 300 Robotic | `SBS 300 Robotic - Sim <N>` |
| Agilent VSpin with Access2 loader | `Microplate Centrifuge - Sim <N>` |
| Liconic STX110 | `STX110-HCBT - Sim <N>` |

The plate stand has no connector: it is only a set of nests for the arm.

## Tecan Infinite 200 Pro (plate reader)

All levels use this reader. Lab 4's ELISA uses the OPD substrate, stopped with acid, which is read at 492 nm.

Connector `tecan-infinite-200` 0.2.0. Features: `measurement_controller`, `carrier_controller`, `filter_controller`.

| Command | Parameters | Returns |
|---|---|---|
| `carrier_controller.extend()`, `retract()` | none | nothing |
| `measurement_controller.read_absorbance(...)` | `wavelength` (nm), `reference_wavelength` (0 for none), `bandwidth` (nm), `flashes`, `settle_time` (ms), `plate_layout` (`"96"`), `wells` (the list of wells to read, such as `["A1", "A2"]`; give all 96 names for a full plate) | dict with `Wavelength`, `Bandwidth`, `WellIds`, `Absorbances` (a list in the order of `WellIds`) |

Rules and simulation:

- The simulated filter is 492 nm with 10 nm bandwidth. Read with `wavelength=492`, `reference_wavelength=0`,
  `bandwidth=10`, `flashes=10`, `settle_time=0`, `plate_layout="96"`. Another wavelength raises
  `NoAbsorbanceFilterInstalledError`.
- Extend the carrier to load or unload a plate. Retract it before the read.
- The simulation returns the same value in every row of a column, from 0.0 in column 1 to about 0.0082 in
  column 12, on every read. It does not sense a plate. A read takes a few seconds (2 wells: about 3.5 s).

## QInstruments BioShake 3000-T elm (shaker)

Connector 0.4.0. Features: `shaker_controller`, `clamp_controller`, `device_state_provider`, `configuration_service`.

| Command | Parameters |
|---|---|
| `clamp_controller.secure()`, `release()` | none |
| `shaker_controller.start_for_time(...)` | `speed` (rpm), `acceleration` (s), `duration` (s, 1 to 999,999) |
| `shaker_controller.start(...)` | `speed`, `acceleration`; runs until `stop()` |
| `shaker_controller.stop()`, `home()`, `emergency_stop()` | none |

Rules:

- Secure the clamp before you shake. Otherwise the start raises `LabwareNotSecured`.
- The shaker must be idle (`DeviceStateException`) and not in ECO mode (`EcoModeActive`). To leave ECO mode, call
  `configuration_service.leave_eco_mode()`.
- `start_for_time` returns after the run. If it fails or is cancelled, the shaker stops.
- Release the clamp after the shake.

Simulation: speed 100 to 2,500 rpm, acceleration 1 to 10 s. The shake takes `duration` in real time. The
acceleration is not simulated. The clamp does not sense a plate, and the simulation reports no device errors.

The speed limits above come from the simulation code. A real BioShake 3000-T elm can have other limits.

The 3000-T also heats the plate. No level uses the temperature: leave it off.

## Hettich SBS 300 (centrifuge)

Connector `hettich-c-control-series` 0.3.0, simulated model `SBS_300_R`: 2 positions, radius 104 mm, maximum
6,300 rpm and 4,615 × g.

| Command | Parameters |
|---|---|
| `door_controller.open()`, `close()` | none; about 10 s each |
| `rotor_movement_controller.move_to(...)` | `position` (1 or 2), `fast` (bool) |
| `centrifuge_controller.update(...)` | see the list below |
| `centrifuge_controller.start()` | none; returns at standstill |
| `centrifuge_controller.stop()`, `get_config()` | none |

`update` parameters:

- `rcf_mode`: `True` runs on `target_rcf` (× g), `False` on `target_speed` (rpm, at least 50). Give both targets.
  In RCF mode, give a `target_speed` that is at least `brake_cutoff_speed`. Use the rpm that gives the same force
  at radius 104 mm: 300 × g → `target_speed=1600`, 1,000 × g → `target_speed=2930`.
- `radius` (mm): the device converts speed to RCF with it. Use the value from `get_config()`.
- `runtime` (s, 0 to 59,999; 0 is continuous).
- `ramp` (1 to 9) and `brake` (0 to 9). Level 9 is the fastest. Brake 0 is free coast.
- `brake_cutoff_speed` (rpm, 50 to `target_speed`): below this speed the brake stops.
- `time_at_speed`: `True` counts the runtime from the moment the rotor reaches the target speed.

RCF: `1.118e-6 × radius_mm × rpm²`. At 104 mm, 1,000 × g is 2,933 rpm.

Rules: `start` raises `DoorOpenError`, `RunInProgressError`, `NoRotorError`, or `MaxCyclesPassedError`. The door
opens only at standstill. To load a position, use `move_to`, then open the door. `move_to` also ends positioning
mode, which a run needs.

Simulation timing (real time):

- Ramp time of level L is `60 + 67.5 × (9 − L)` s: 60 s at level 9, 600 s at level 1. The brake uses the same
  formula. Brake 0 takes about 100 minutes.
- Below the cutoff, the rotor slows by 2 rpm/s: 25 s from 50 rpm.
- With `time_at_speed=False`, the ramp counts as runtime.

| Ramp, brake | `time_at_speed` | Start to standstill | Time at 1,000 × g |
|---|---|---|---|
| 9, 9 | `False` | 205 s | 60 s |
| 8, 9 | `False` | 212.5 s | 0 s |
| 9, 8 | `False` | 272.5 s | 60 s |
| 9, 9 | `True` | 265 s | 120 s |

The times in the table come from the simulation code: 120 s runtime, cutoff 50 rpm, door travel not included.

Temperature: `temperature_controller.update(target=37.0)` sets the target (half-degree steps; up to 40 °C on the
cooled SBS 300). `temperature_controller.subscribe_current()` streams the actual value. The simulation moves about
1 °C/s at first and slower near the target: from 4 °C to 36.5 °C takes more than 1 minute.

Robotic door and positions: `rotor_movement_controller.move_to(position=1, fast=True)` takes about 4 s, and works
with the door open. `door_controller.open()` and `close()` take about 10 s. The arm loads the position at the door.

Measured on the simulation: a 30 s run at 500 × g with ramp 9, brake 9, and `brake_cutoff_speed=300` took 272 s
from `start` to standstill. Below the cutoff the rotor slows by only 2 rpm/s. Use a low cutoff, for example 50.

Simulation faults: the rotor starts at 9,990 of 10,000 cycles. After 10 completed runs, `start` raises
`MaxCyclesPassedError`. Call `error_controller.acknowledge_max_cycles()` to continue. The counter persists until
the connector restarts. Imbalance is not simulated.

## Liconic STX110 (incubator)

Connector `liconic-storex` (display name `STX110-HCBT - Sim <N>`). Features: `initialization_controller`,
`plate_storage_controller`, `carbon_dioxide_controller`, `device_status_provider`, `door_provider`.

| Command | Parameters |
|---|---|
| `initialization_controller.initialize()` | none |
| `plate_storage_controller.unload(...)` | `cassette` (1 to 5), `level` (1 to 22): slot to transfer station |
| `plate_storage_controller.load(...)` | `cassette`, `level`: transfer station to slot |
| `plate_storage_controller.check_plate_present(...)` | `cassette`, `level` |
| `plate_storage_controller.get_transfer_occupied()`, `get_handler_occupied()` | none |
| `carbon_dioxide_controller.update(...)` | `target` (%) |
| `initialization_controller.reset()`, `soft_reset()` | none |

Rules:

- Run `initialize` once after a connector restart. A new `Client()` does not need it again, and a second call does
  no harm. Before it, plate commands are refused.
- `load` needs a plate on the transfer station, or it raises `StateError` ("No plate on the transfer station").
- The arm picks and places at the transfer station only. It never reaches into a cassette.
- The connector has no temperature command. The incubator holds 37 °C.

Simulation: `initialize` takes 0.4 s, `unload` and `load` about 0.5 s. The CO2 reading follows a new target about
30 s later.

The simulation keeps plate tokens per slot, and it knows the transfer station only through its own commands:

- It starts with tokens in 3 slots: `C1_L1`, `C1_L2`, and `C3_L5`. `unload` of a slot without a token fails with
  `BarcodeError: UnloadPlate returned -25: Plate not detected`.
- It does not sense the arm. After the arm takes a plate off the transfer station, the next `unload` fails with
  `StateError: The transfer station already holds a plate`. After the arm puts a plate down, `load` fails with
  `StateError: No plate on the transfer station`.

Call `sync_for()` from [`shared/utils/stx_sim.py`](shared/src/shared/utils/stx_sim.py) right before each `unload`
and `load`. It moves the simulation's tokens so that the command finds the state it needs, and it logs each
correction. The tokens carry no identity: your workflow tracks the real plates.

## Agilent VSpin with Access2 loader (centrifuge)

Connector `agilent-microplate-centrifuge` 0.4.0.

| Command | Parameters |
|---|---|
| `device_service.initialize(...)` | `skip_autoloader` (give `False`) |
| `autoloader_controller.load(...)`, `unload(...)` | `bucket_number` (1 or 2) |
| `centrifuge_controller.start(...)` | `speed` (rpm, 1 to 1,875), `duration` (s), `acceleration`, `deceleration` (0 to 1) |
| `centrifuge_controller.home()`, `stop()`, `open(bucket_number)` | as named |

Rules:

- Run `initialize` once after a connector restart (a second call does no harm). Before it, every move raises
  `NotInitializedError`.
- `load` takes the plate from the loader stage, turns the rotor, opens the door, puts the plate in the bucket, and
  closes the door. `unload` does the reverse. The connector has no separate command for the stage.
- `start` locks the door, spins, and homes the rotor again. An unhomed rotor raises `NotInHomeError`.
- The maximum speed is 1,875 rpm.
- Give `acceleration` and `deceleration` above 0. The value 0 passes the validation, but the spin divides by it.
- Other errors: `NoPlateOnStageError`, `NoPlateInCentrifugeError`, `BucketPositionNotCalibratedError`.

Simulation: the plate sensor always reports a plate, so `load` and `unload` never fail for a missing plate.
Measured: `initialize` 3.7 s, `load` 14 s, `unload` 10 s, a 30 s spin at 1,000 rpm 47 s. A spin
takes the ramp time plus `duration` in real time, and the deceleration is instant. The ramp time is
`(speed / 60 × 8,000) / (12,903.2 × acceleration)` s: 19.4 s at 1,875 rpm and acceleration 1.

## PreciseFlex 400 on a linear rail (robot arm)

Connector `brooks-preciseflex-400` 0.6.0. On an arm with a rail, the move commands have a `_with_rail` form with
a `rail` coordinate in mm. The arm and the rail move in one motion.

| Command | Parameters |
|---|---|
| `movement_controller.home()` | none |
| `movement_controller.move_to_with_rail(...)` | `x`, `y`, `z` (mm), `w` (degrees), `rail` (mm), `configuration`, `profile` |
| `joint_movement_controller.move_to_with_rail(...)` | `column` (mm), `shoulder`, `elbow`, `wrist` (degrees), `rail`, `profile` |
| `gripper_controller.grab(...)`, `release(...)` | `width` (mm), `speed` (1 to 100 %), `force` (N, grab only) |
| `transport_controller.pick_up_cartesian_with_rail(...)` | poses and a profile per segment, `width`, `grip_speed`, `force` |
| `transport_controller.put_down_cartesian_with_rail(...)` | the same, without `force` |

Values:

- `configuration`: `"Unchanged"`, `"Righty"`, or `"Lefty"`. `movement_controller.check_reachable(...)` tests a pose
  without a move.
- `profile`: slot −5 to 20. In the simulation, slot n runs at 20 × n % of rated speed, maximum 100 %.
- A pose is `{"X", "Y", "Z", "W", "Rail"}`. The transport commands also have `_joints_with_rail` forms.
- Jaw: 73 to 133 mm. The production arm grips plates at 124.0 mm and opens to 133.0 mm. `force` is at most 15 N.
  Give `speed` and `force` as decimals (`50.0`), not integers.
- The rail is centered on 0: a 1,000 mm rail runs from −500 to +500 mm, as in the level 4 bench sketch.

The platform stores teach points. The connector does not read them. A workflow reads a teach point and sends its
joints to `joint_movement_controller.move_to_with_rail`. An `APPROACH_…` point is calculated: it has `origin`
`CALCULATED`, a `parent_id`, and an `offset`. The platform fills its `joints` too, so use `joints` for every kind. The SDK 0.23 client has these methods:

- `create_teach_point(device_id, name, joints, kind, ...)`: `joints` has the keys `column`, `shoulder`, `elbow`,
  `wrist`, `gripper`, and `rail`. `kind` is `NEST`, `APPROACH`, `TRANSITION`, `SAFE`, `HOTEL`, or `HOTEL_APPROACH`.
- `list_teach_points(device_id)`, `get_teach_point(device_id, teach_point_id)`.
- `create_teach_group(device_id, name, kind, description, members)`: `kind` is `NEST`, `SAFE`, or `HOTEL`.

The `device_id` is the platform device ID, not the service ID. The device lists its service ID in `server_uuids`
(`list_devices`, `get_device`). Create teach points only on the PF400 of your own set. From a service ID to the
device ID and its teach points:

```python
arm_service_id = check_device(f"PF400 750 mm, extended reach, on rail - Sim {n}")
page = await Client().list_devices(auto=True)
arm = next(d for d in page if arm_service_id in (d.server_uuids or []))
points = {p.name: p for p in await Client().list_teach_points(arm.id, auto=True)}
```

Simulation:

- The arm accepts every reachable pose. A pose out of reach (code −1039 or −1040) or past a soft stop (−1012)
  raises `MotionFaultError`.
- Moves take real time at the profile speed. Rated speeds: rail 750 mm/s, column 500 mm/s.
- `grab` always succeeds. The simulation does not know where a plate is.
- Call `home` before the first move of a run.

## The workcell

The devices of a set stand in one row on one side of the rail. The arm reaches only that side: the shoulder
stops at ±93°. The Liconic STX110 stands at the −Y end of the rail and the Hettich SBS 300 at the +Y end.

Each station has 4 teach points on the PF400 of your set. The names follow the UniteLabs lab: the kind, then the
device and position in capitals, for example `NEST_BIOSHAKE 3000-T ELM - SIM <N>`. The table gives each nest name.
Build the names from your set number, as for the display names.

- `NEST_…`: the plate position, gripper closed on the plate (124.0 mm). It has a grasp: open 133.0 mm,
  close 124.0 mm, force 10.0 N.
- `APPROACH_…`: 25 mm above the nest (calculated from the nest).
- `TRANSITION_…`: in front of the station, 120 mm higher and away from the device.
- `SAFE_…`: the arm folded (shoulder 0°, elbow 180°) at the rail position of the station.

A move to a station: `SAFE` → `TRANSITION` → `APPROACH` → `NEST`, then grab or release, then back
`APPROACH` → `TRANSITION` → `SAFE`. Move with `joint_movement_controller.move_to_with_rail` and the joints of
the teach point. Do not change or delete these teach points. Add your own as `<TEAM_NAME>/<name>` if you need
more.

| Station | What it is | Y (mm) | Rail (mm) | Nest teach point |
|---|---|---|---|---|
| `STX_TRANSFER` | Liconic STX110 transfer station | -950 | -500 | `NEST_STX110-HCBT - SIM <N> - TRANSFER STATION` |
| `IN_1` | Plate stand IN_1 | -700 | -500 | `NEST_PLATE STAND - SIM <N> - IN_1` |
| `IN_2` | Plate stand IN_2 | -565 | -500 | `NEST_PLATE STAND - SIM <N> - IN_2` |
| `OUT_1` | Plate stand OUT_1 | -430 | -430 | `NEST_PLATE STAND - SIM <N> - OUT_1` |
| `OUT_2` | Plate stand OUT_2 | -295 | -295 | `NEST_PLATE STAND - SIM <N> - OUT_2` |
| `BIOSHAKE` | BioShake 3000-T elm | -110 | -110 | `NEST_BIOSHAKE 3000-T ELM - SIM <N>` |
| `READER` | Infinite 200 Pro, carrier extended | 150 | 150 | `NEST_INFINITE 200 PRO - SIM <N> - CARRIER` |
| `VSPIN_LOADER` | VSpin, Access2 loader stage | 550 | 500 | `NEST_MICROPLATE CENTRIFUGE - SIM <N> - ACCESS2 STAGE` |
| `HETTICH` | Hettich SBS 300 Robotic, rotor position at the door | 950 | 500 | `NEST_SBS 300 ROBOTIC - SIM <N> - ROTOR DOOR` |

Positions inside devices have these names in a `history`:

- `STX_C<cassette>_L<level>`: an incubator slot. The incubator moves the plate between a slot and
  `STX_TRANSFER`.
- `HETTICH_POSITION_1` and `HETTICH_POSITION_2`: the rotor positions. The robotic door shows the position that
  `move_to` selects, and the arm puts the plate into it at the `HETTICH` station. In a `history`, this is one move
  of the arm, to `HETTICH_POSITION_n`. There is no entry with `HETTICH`.
- `VSPIN_BUCKET_1` and `VSPIN_BUCKET_2`: the VSpin buckets. The arm puts the plate on `VSPIN_LOADER`, and the
  Access2 loader moves it into a bucket: 2 entries.

Frame: Y along the rail (Y = rail position + arm offset), X across the rail toward the devices, Z up from the
bench top, in mm. Read the teach points with `Client().list_teach_points(device_id)`.

