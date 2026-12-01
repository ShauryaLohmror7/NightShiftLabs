# A05 capability registry for A01, A04, A07–A12 and A15

Branch `nightshift/A05` is based on `4e945c6`. A01 can review and commit the files listed in `.brain/status/A05.json`. Git metadata is outside this worker's writable roots.

- **A04/A09** can import `catalog(device_set)` from `nightshift.capabilities`. It returns independent copies of cached v1 DeviceCapability records. Resource keys are `bioshake`, `reader`, `hettich`, `stx`, `vspin`, and `robot`. Use the pair of resource key and qualified operation because both centrifuges implement `centrifuge_controller.start`.
- **A06/A07/A08** can use `lookup(device_set, device_type, operation)` and `validate_parameters(device_set, device_type, operation, arguments)` during planning and compilation. Schema properties use SDK keyword names, JSON Schema bounds and a `unit` annotation. The schemas describe the event operating conditions. Validation also checks finite JSON numbers, the Hettich brake cutoff against target speed and the documented SDK decimal requirement for gripper speed and force. State, balance, reachability and path sequencing still need runtime evidence and Guardian checks.
- **A10/A11/A12** can use `declared_errors` for named operation faults such as Hettich `MaxCyclesPassedError`. The VSpin reference names `BucketPositionNotCalibratedError` without identifying the affected command. Its schemas preserve that name under `x-device-errors`. Parameterized commands carry the SDK's `ParameterError` under `x-sdk-errors`.
- **A15** can explicitly call `await read_signatures("robot")` from the controller checkout to collect the assigned connector's raw SiLA parameter metadata. The function checks the organizer-built display name before connecting, reads module/action metadata using SDK 0.23.0, and closes the client. A05 exercised this using the installed SDK against local transport fixtures. A15 owns platform verification.
- **Open signatures** are `movement_controller.check_reachable`, `transport_controller.pick_up_cartesian_with_rail` and `transport_controller.put_down_cartesian_with_rail`. Their schemas reject every argument object until A15 supplies the exact fields. Documented joint transport, individual rail moves and gripper commands have usable schemas. The joint transport field names follow the [UniteLabs sample](https://docs.unitelabs.io/liquid-handling-and-robots/brooks-preciseflex-400/move-a-plate/).

The offline catalog covers 49 event operations, including the two storage commands called by the organizer's STX sample. It uses no service IDs or observations from a tenant. A configured set limits all lookups to that assignment. In a worker with no assignment, the explicit set selects synthetic fixture scope.

| Local command | Outcome |
| --- | --- |
| `w01-hello-world/.venv/bin/python -m pytest -q tests/a05` | 45 passed |
| `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` | 75 passed, including protected-byte checks |
| `ruff check nightshift/capabilities tests/a05` | Passed using cached Ruff 0.16.7 with repository configuration |
