# A06 compiler bindings for A04, A02 and A15

The four-argument facade accepts the frozen models. Pass a new or empty workflow directory as output_dir. Its basename supplies the project slug. An optional keyword-only display_name carries the organizer's workflow name, otherwise the experiment ID supplies it. The controller places the package beside shared/ and runs the official deploy script. No device set or team name is accepted from a plan.

Device actions use the raw qualified connector operation and parameters from A05. Supported resources are reader and bioshake. Reader calls use carrier_controller.extend, carrier_controller.retract and measurement_controller.read_absorbance (all seven optical/layout/well parameters). A shake requires the explicit three actions clamp_controller.secure → shaker_controller.start_for_time → clamp_controller.release with direct dependencies and matching guards. The compiler emits a single phase with finally cleanup and retains three source-map entries.

The v1 contracts leave non-device operation names open. This branch supports operator.input (closed JSON object schema with required primitive fields and optional string enums), operator.confirm (empty form), wait (duration_s), science.wash_result and result.project. A field reference is {"action_id": "...", "field": "..."} and needs a direct depends_on edge. science.wash_result takes barcode from a form, readings and wavelength_nm from one reader action and a finite threshold. result.project takes {"fields": {"output_key": <reference>, ...}}. Unique unconditionally produced spec keys are also collected directly. Expected effects never supply result values.

A returned CompiledWorkflow carries directory, files and action_map indexed by original action ID. Locations carry package-relative path, function, line and requirement IDs. An ErrorEnvelope indicates rejection. A09 owns immutable plan approval and scientific/state checks. Timing windows and other device families need additional reviewed templates. Please reconcile any differing planner spellings via the lead before enabling execution.

## Guardian and controller integration

The A09 handoff in integration commit bc20d62 requires a fresh observed LabState immediately before dispatch for guard.recheck. The deployed package has no reviewed runtime snapshot provider or guard adapter. compile_plan returns ErrorEnvelope(code="unbound_runtime_guard") carrying the original issue for every guard.* obligation, before creating files. A09 currently emits this obligation on device actions and manual plate moves. A01/A08/A09/A15 need to agree on the bundled snapshot provider and guard callable. A06 can then emit it immediately before the mapped action, including each step of the clamp group. Preserve the verdict and its issues when passing it to the compiler.

The compiler honors A09 expected_effects.output_keys declarations against actual template outputs. Mutually exclusive reporters may supply a result key across an exhaustive boolean or string-enum branch. A08 robot transfers, centrifuge balance/occupancy checks and time-window checks await reviewed runtime bindings. A04's non-device spellings still need integration confirmation. A15 owns team identity, organizer display name, deployment and real runs.

## Verification

Run the following from the A06 worktree.

- `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests w01-hello-world/tests` passed 54 tests, including 24 A06 tests.
- `w01-hello-world/.venv/bin/python scripts/check.py` exited 1. Protected files and the protected section passed. The isolated worker has no .env, scored workflow directory or SUBMISSION.md.
- The two offline integration cases below passed against bc20d62. The generated package passed the unmodified organizer check_workflows gate, imported SDK 0.23 decorators, and used real A07/A14 function bodies against a mocked reader client. The second case preserved a real A09 guard.recheck warning. Running the Prefect-engine case requires a host permitting the local Prefect test server to bind to 127.0.0.1. Here prefect_test_harness raised PermissionError at socket.bind before workflow startup.
- Cached Ruff 0.15.17 check and format --check passed for nightshift/compiler and tests/a06. No device commands or deploy requests were sent.

Pin an isolated integration tree for reproducing the two offline cases:

```sh
tmpdeps=$(mktemp -d)
git archive bc20d62 shared/src/shared nightshift contracts scripts/check.py pytest.ini | tar -xf - -C "$tmpdeps"
cp -R nightshift/compiler "$tmpdeps/nightshift/"
mkdir "$tmpdeps/tests"
cp -R tests/a06 "$tmpdeps/tests/"
qa_python=$PWD/w01-hello-world/.venv/bin/python
cd "$tmpdeps"
PYTHONPATH="$PWD/shared/src:$PWD" PREFECT_HOME="$PWD/prefect" "$qa_python" -m pytest -q --color=no tests/a06/integrated_entrypoint.py -k 'not prefect' --tb=short
```

On an integrated host with loopback access, run `w01-hello-world/.venv/bin/python -m pytest -q tests/a06/integrated_entrypoint.py` to include the full SDK engine case. The A06 worker Git index and object store are outside writable roots. A01 owns review, commit and integration of the four paths listed in A06.json.
