# A06 reader mean end-to-end handoff

The actual A03 extractor and A04 planner accepted “Read B3, F7, H11 at 492 nm. Compute the mean absorbance. RESULT keys: readings, mean.” A09 passed the graph with guard.recheck on both device actions. compile_plan(spec, plan, verdict, destination, local_reader_mock=True) emitted SDK phases with one source location per action. The plate_mean template requires read_action_id to name a direct absorbance-read dependency. It passes the observed mapping and the wells from that exact read to shared.library.science.plate_mean.

bind_local_reader supplies the process-local fixture and its observation function. Before each reader command the generated phase calls A09 guard_action with the original spec, plan, action ID and a new local_mock observation. The harness binds A07's real decorated reader steps to a mock SiLA connector. A07 checked the assigned service, issued its normal command and paired reversed well IDs with the connector absorbances. A14 returned mean 0.04 for B3=0.03, F7=0.02 and H11=0.07. Two SDK runs completed from the generated workflow entrypoint. The third stopped at the dispatch-time interlock without a measurement or RESULT. Each successful run's recorded Prefect phase times also passed A09 as an observed Schedule. This is local SDK evidence.

The standard compiler target continues to reject outstanding device guards until a bundled production observation/dispatch adapter exists. A mock reader artifact depends on the local compiler package and an explicitly bound fixture. The new mode binds only the reviewed reader commands. Guard obligations from platform or replay evidence and unsupported guards return the original issue. Existing suites cover forms, conditional branches, finite form retries and concurrent reader/shaker phases.

## Carrier repair

The second source request describes the raw optical command and the identical mean computation. The first planner version lacked a retraction and A09 reported exactly one blocking issue. Its initial plan and complete verdict follow. A04 inserted the retraction and updated only the read dependency. It preserved the immutable experiment, all read settings and the original mean action. The repaired graph passed A09 and the decorated SDK run.

Source request

Run reader.measurement_controller.read_absorbance with {"wells": ["B3", "F7", "H11"], "wavelength": 492, "reference_wavelength": 0, "bandwidth": 10, "flashes": 10, "settle_time": 0, "plate_layout": "96"}. Compute the mean absorbance. RESULT keys: readings, mean.

```json
{
  "initial_plan": {
    "experiment_id": "optics-practice",
    "plan_version": "p1-2b7722c2667dbf0365c094bfc7c5cc8056e81d22576a327ec4103d4bc258cfb1-264c56fb92895a2bd7a4023d522d5453081b00f13b569c6315863136366ed400",
    "reason": "Built from source requirements and the supplied capability catalog.",
    "actions": [
      {
        "action_id": "r1-command",
        "kind": "device",
        "operation": "measurement_controller.read_absorbance",
        "parameters": {
          "wells": [
            "B3",
            "F7",
            "H11"
          ],
          "wavelength": 492,
          "reference_wavelength": 0,
          "bandwidth": 10,
          "flashes": 10,
          "settle_time": 0,
          "plate_layout": "96"
        },
        "requirement_ids": [
          "r1",
          "r3"
        ],
        "resources": [
          "reader"
        ],
        "expected_effects": {
          "outputs_schema": {
            "type": "object",
            "properties": {
              "readings": {
                "type": "object"
              },
              "wavelength_nm": {
                "type": "number"
              }
            },
            "required": [
              "readings",
              "wavelength_nm"
            ],
            "additionalProperties": false
          },
          "output_keys": [
            "readings"
          ]
        }
      },
      {
        "action_id": "r2-mean",
        "kind": "compute",
        "operation": "plate_mean",
        "parameters": {
          "read_action_id": "r1-command"
        },
        "requirement_ids": [
          "r2",
          "r3"
        ],
        "depends_on": [
          "r1-command"
        ],
        "expected_effects": {
          "outputs_schema": {
            "type": "object",
            "properties": {
              "mean": {
                "type": "number"
              }
            },
            "required": [
              "mean"
            ],
            "additionalProperties": false
          },
          "output_keys": [
            "mean"
          ]
        }
      }
    ]
  },
  "initial_verdict": {
    "plan_version": "p1-2b7722c2667dbf0365c094bfc7c5cc8056e81d22576a327ec4103d4bc258cfb1-264c56fb92895a2bd7a4023d522d5453081b00f13b569c6315863136366ed400",
    "status": "failed",
    "issues": [
      {
        "rule_id": "state.interlock",
        "severity": "error",
        "action_id": "r1-command",
        "expected": {
          "reader.carrier": [
            "retracted"
          ]
        },
        "actual": {
          "reader.carrier": "extended"
        },
        "source_ref": "mock-observation-1",
        "remediation": "Confirm the current state and establish the required interlock before dispatch."
      },
      {
        "rule_id": "guard.recheck",
        "severity": "warning",
        "action_id": "r1-command",
        "expected": "guard_action on a fresh snapshot immediately before dispatch",
        "actual": {
          "source": "local_mock",
          "snapshot_evidence": [
            "mock-observation-1"
          ],
          "projected_from": []
        },
        "source_ref": "LabState",
        "remediation": "Stop on any runtime issue and reconcile actual state."
      }
    ]
  },
  "repaired_plan_version": "p1-2b7722c2667dbf0365c094bfc7c5cc8056e81d22576a327ec4103d4bc258cfb1-e26700e723fa7b78463d78dee0a805c78129cc150ed21b245371d4f5ee28793a",
  "changed_action_ids": [
    "r1-command-retract-carrier",
    "r1-command"
  ]
}
```

## Reproduce from nightshift/A06

```sh
snap=$(mktemp -d)
git archive 654aeeb nightshift shared/src/shared contracts tests/a03 tests/a04 tests/a05 tests/a06 tests/a07 tests/a09 tests/a14 scripts/check.py pytest.ini challenges DEVICES.md | tar -xf - -C "$snap"
cp -R nightshift/compiler/ "$snap/nightshift/compiler/"
cp -R tests/a06/ "$snap/tests/a06/"
qa_python=$PWD/w01-hello-world/.venv/bin/python
cd "$snap"
PYTHONPATH="$PWD/shared/src:$PWD" PREFECT_HOME="$PWD/test-home" "$qa_python" -m pytest --import-mode=importlib -q --tb=short tests/a03 tests/a04 tests/a05 tests/a06 tests/a07 tests/a09 tests/a14 --color=no
```

All 336 tests passed. To run just the three new decorated entrypoint scenarios, select tests/a06/test_reader_mean_pipeline.py. The test uses an in-process Prefect API, temporary SQLite, and local mocked instrument I/O. It requires no listener or platform credentials. A13's scheduler package was absent in snapshot 654aeeb. On a snapshot containing nightshift.scheduling, these same tests call schedule(plan, state) and revalidate the candidate before compilation. A13/A01 should run that gate when the scheduler lands.

Worker-only command `w01-hello-world/.venv/bin/python -m pytest -q --color=no tests/a06/test_compiler.py --tb=short` passed 32 tests. Ruff check passed. The official worker check exited 1 for the missing .env and SUBMISSION.md. Protected and Level 1 checks passed. The follow-up diff is uncommitted on nightshift/A06 at 0312f47 for A01 review.
