"""Record the existing A08 robot-step test at its offline SDK boundary.

Run from the repository root with its test environment:
  PYTHONPATH=.:shared/src w01-hello-world/.venv/bin/python scripts/record-workcell-replay.py web/public/replays/local-sdk-transfer.json
Each mock SDK acknowledgement waits 0.18 s for visibly distinct playback frames.
The step's actual NIGHTSHIFT_EVENT records retain their original timestamps.
This rehearsal contains no device telemetry, scientific result or platform run.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from nightshift.contracts import ExecutionEvent, LabState

CASE = "tests/a08/test_robot.py::test_exact_taught_joints_and_gripper_path"


class Recorder:
    def __init__(self):
        self.events = []
        self.run_id = f"local-sdk-{uuid4()}"

    def record(self, kind, payload, *, timestamp=None, **identity):
        event = ExecutionEvent(
            run_id=self.run_id, event_id=f"{self.run_id}-{len(self.events) + 1}",
            sequence=len(self.events) + 1, source="local_mock", plan_version="a08-sdk-rehearsal",
            kind=kind, timestamp=timestamp or datetime.now(UTC), payload=payload, **identity,
        )
        self.events.append(event)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_call(self, item):
        from shared.steps.robot import _helpers
        from shared.utils import evidence

        rig, patch = item.funcargs["rig"], item.funcargs["monkeypatch"]
        if _helpers.Client is not rig.factory or not isinstance(rig.factory, Mock):
            raise RuntimeError("The A08 offline client fixture is required")
        # No client is opened outside the test's in-memory SDK fixture.
        seeded = dict(item.funcargs["snapshot"])
        seeded.update(source="local_mock", timestamp=datetime.now(UTC), evidence_ids=("A08 offline test setup",))
        initial = LabState(**seeded)
        self.record("lab_state.observed", initial.model_dump(mode="json"), timestamp=initial.timestamp)

        def logged(line):
            if line.startswith(evidence.PREFIX):
                item = json.loads(line[len(evidence.PREFIX):])
                timestamp = datetime.fromisoformat(item.pop("timestamp"))
                self.record(timestamp=timestamp, **item)

        logger = Mock()
        logger.info.side_effect = logged
        patch.setattr(evidence, "get_logger", lambda: logger)
        stations = {device: name for name, device in item.module.NESTS.items()}

        def install(command, feature):
            if not isinstance(command, AsyncMock):
                raise RuntimeError("An in-memory SDK command is required")
            original = command.side_effect

            async def acknowledged(**arguments):
                await asyncio.sleep(0.18)
                result = await original(**arguments)
                if feature == "pose":
                    # The test rig supplies synthetic joint vectors. Publish only
                    # the named SAFE station of a matching acknowledged move.
                    joints = {k: v for k, v in arguments.items() if k != "profile"}
                    for point in rig.points:
                        if point.kind == "SAFE" and joints == {k: v for k, v in point.joints.items() if k != "gripper"}:
                            station = stations[point.name.removeprefix("SAFE_")]
                            self.resources(item.module.ARM, {"robot.pose": "SAFE_" + station})
                            break
                else:
                    self.resources(item.module.ARM, {"robot.gripper": feature, "robot.gripper_width_mm": arguments["width"]})
                return result

            patch.setattr(command, "side_effect", acknowledged)

        install(rig.arm.joint_movement_controller.move_to_with_rail, "pose")
        install(rig.arm.gripper_controller.grab, "holding")
        install(rig.arm.gripper_controller.release, "empty")

    def resources(self, device, fields):
        self.record("workcell.resources.observed", {
            "resources": fields, "observation_method": "acknowledged in-memory SDK command",
        }, device_id=device)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    target = parser.parse_args().output
    recorder = Recorder()
    status = pytest.main(["-q", "-p", "no:cacheprovider", CASE], plugins=[recorder])
    if status != 0:
        raise SystemExit(status)
    if not any(event.kind == "plate.location.observed" for event in recorder.events):
        raise SystemExit("The tested workflow did not log an observed placement")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps([e.model_dump(mode="json") for e in recorder.events], indent=2) + "\n")
    print(f"Recorded {len(recorder.events)} local SDK events in {target}")


if __name__ == "__main__":
    main()
