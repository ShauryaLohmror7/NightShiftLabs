# A07 instrument adapters for A01, A05, A06, A08 and A15

Branch `nightshift/A07`, base `4e945c6`. The updated local origin/main ref at `e1369b5` already contains the first-slice shaker/reader steps and the A15 workflow. Their public signatures match this worktree. The remaining first-slice diff sorts exports and formats helpers and exceptions. Integrate the Hettich, VSpin and STX packages, tests/a07 and both A07 handoffs after review. The linked worktree's Git index and refs are outside the worker's writable roots. All files for review are inventoried by `git ls-files --others --exclude-standard` here.

## Compiler and workcell

Import async steps from the package under `shared.steps`. See A07-first-slice-and-workcell.md for the operator/robot handoff and lock ownership. A05 supplies the command and unit catalog. Do not generate unrestricted feature or method names. Some A07 steps cover more than one low-level command. Match complete sequences when lowering plans and retain action-to-step correspondence.

| Package | Steps and SDK evidence from DEVICES.md |
| --- | --- |
| bioshake | secure_clamp and release_clamp call clamp_controller.secure/release. shake_plate maps rpm, duration in seconds and acceleration in seconds to shaker_controller.start_for_time(speed, acceleration, duration). It returns actual call start/end and speed_rpm. |
| reader | extend_carrier and retract_carrier call carrier_controller. read_absorbance and read_absorbance_timed use measurement_controller.read_absorbance with 492 nm, reference 0, bandwidth 10 nm, 10 flashes, settle time 0 ms, layout "96" and explicit wells. Pair WellIds with Absorbances from the reply. The timed variant includes at for kinetic reads. |
| hettich | open_position calls rotor_movement_controller.move_to(position, fast=True) then door_controller.open. close_door calls door_controller.close. spin_plates reads centrifuge_controller.get_config, takes its rotor radius in mm, sends every update field, then awaits start to standstill. runtime_s must be positive for this finite-run step. It returns UTC start/end and the actual settings sent. acknowledge_max_cycles calls error_controller.acknowledge_max_cycles separately; a phase owns the decision on a specific start refusal. prewarm(device, target_celsius, minimum_celsius, timeout_s) sets the target, opens the current-temperature subscription, records each received value until threshold and closes the stream on success/error/timeout. |
| vspin | initialize_loader calls device_service.initialize(skip_autoloader=False). load_bucket and unload_bucket call autoloader_controller. home_rotor calls centrifuge_controller.home. spin_plates uses centrifuge_controller.start with rpm, duration in seconds and fractions above 0 up to 1, returning actual UTC command start/end, speed and duration. |
| stx | initialize_incubator calls initialization_controller.initialize. set_co2(device, target_percent) calls carbon_dioxide_controller.update. load_slot and unload_slot call the organizer's sync_for immediately before plate_storage_controller.load/unload on the event simulation. Use only its transfer station for arm operations. |

For both spin_plates steps supply keyword-only occupant IDs (position_1 and position_2 for Hettich, bucket_1 and bucket_2 for VSpin) and balanced from independently verified current evidence. Each adapter rejects absent or duplicate IDs and unconfirmed balance. The device simulators cannot confirm physical plate identity or imbalance. A08 holds the occupancy and lock while moving and spinning. Reconcile unknown outcomes; device adapters propagate errors and never retry motion.

## Evidence and checks

SDK 0.23.0 is installed in w01-hello-world/.venv. Inspected Client.get_service(self, service_id), the client async context manager, step(cache_policy=...) and the subscription async context/iterator. The docs MCP returned the 0.24.0 ServicesAsyncClient.get_service and automate.decorators.step references. DEVICES.md lists the connector methods and units. Test fixtures cover the documented command shapes. The 96-well reader transport test invokes the installed SDK's actual get_service and Control serialization/response parsing using synthetic metadata. All inventory, commands, tokens and readings used in worker tests are local fixtures.

- `PYTHONPATH=shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a07` — 98 passed.
- `PYTHONPATH=shared/src w01-hello-world/.venv/bin/python -m pytest -q --color=no tests w01-hello-world/tests` — 128 passed, including protected-byte checks, on the worker base.
- `RUFF_CACHE_DIR=/tmp/a07-ruff ~/.cache/uv/archive-v0/uteL6kzpQKUbIP1S/ruff-0.15.17.data/scripts/ruff check shared/src/shared/steps/{bioshake,reader,hettich,vspin,stx} tests/a07` — passed.
- With `format --check` in place of `check` in the same command, all 21 Python files passed.

Only A15 can verify deployed connector data. In particular DEVICES.md gives the Hettich get_config command and 104 mm radius but omits an example response. The adapter accepts one Radius field (SiLA structure) or radius field (SDK multiple named outputs), verifies the event rotor value and fails before update/start for unrecognized evidence. A15 should confirm the shape on its assigned connector before the first advanced spin.
