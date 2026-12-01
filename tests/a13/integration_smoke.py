"""Run from the integrated checkout to exercise A09 and A08 through their public APIs."""

from datetime import timedelta
from pathlib import Path

from nightshift.contracts import (
    Action,
    DeviceCapability,
    ExecutionEvent,
    ExperimentSpec,
    LabState,
    Schedule,
    WorkflowPlan,
)
from nightshift.guardian import validate
from nightshift.scheduling import makespans, replan, schedule
from nightshift.workcell import Workcell


def fixture(cls):
    path = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures" / f"{cls.__name__}.json"
    return cls.model_validate_json(path.read_text())


def check_carrier():
    p = fixture(WorkflowPlan)
    s = fixture(LabState).model_copy(
        update={
            "connection": "connected",
            "plate_locations": {"P": "IN_1"},
            "resource_states": {"reader.carrier": "extended", "duration_estimates_s": {"close-carrier": 1}},
        }
    )
    spec, cap = fixture(ExperimentSpec), fixture(DeviceCapability)
    report = Action(
        action_id="result",
        kind="compute",
        operation="result.project",
        requirement_ids=(),
        depends_on=("close-carrier",),
        expected_effects={"output_keys": list(spec.output_keys)},
    )
    p = p.model_copy(update={"actions": (*p.actions, report)})
    prediction = schedule(p, s)
    assert isinstance(prediction, Schedule), prediction
    assert validate(spec, p, (cap,), s, schedule=prediction).status == "passed"


def check_transfer():
    p = fixture(WorkflowPlan)
    move = Action(
        action_id="move",
        kind="device",
        operation="transfer_plate",
        requirement_ids=(),
        resources=("robot",),
        expected_effects={"plate_move": {"plate": "P", "from": "IN_1", "to": "OUT_1"}},
    )
    p = p.model_copy(update={"actions": (move,)})
    s = fixture(LabState).model_copy(
        update={
            "connection": "connected",
            "plate_locations": {"P": "IN_1"},
            "resource_states": {
                "workcell.empty_locations": ["OUT_1"],
                "robot.homed": True,
                "robot.gripper": "empty",
                "robot.pose": "HOME",
            },
        }
    )
    cell = Workcell("fixture", p.plan_version, s)
    begin = ExecutionEvent(
        event_id="start",
        run_id="fixture",
        sequence=1,
        timestamp=s.timestamp,
        source=s.source,
        kind="workcell.transfer.started",
        plan_version=p.plan_version,
        action_id=move.action_id,
        plate_id="P",
        payload={"from": "IN_1", "to": "OUT_1", "mover": "robot"},
    )
    end = begin.model_copy(
        update={
            "event_id": "end",
            "sequence": 2,
            "timestamp": s.timestamp + timedelta(seconds=12),
            "kind": "workcell.transfer.completed",
            "payload": {"start_event_id": "start"},
        }
    )
    events = [cell.record(begin), cell.record(end)]
    result = replan(p, cell.snapshot(), events)
    assert isinstance(result, Schedule), result
    assert makespans(result)["measured_makespan_s"] == 12


if __name__ == "__main__":
    check_carrier()
    check_transfer()
