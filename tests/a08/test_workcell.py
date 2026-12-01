from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nightshift.contracts import ExecutionEvent, LabState
from nightshift.workcell import Transfer, TransferError, Workcell, inventory, validate_transfer
from shared.steps.robot.routing import CLAIMS, EMPTY

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def state(source="IN_1", destination="OUT_1", **changes):
    resources = {
        EMPTY: [destination],
        "robot.homed": True,
        "robot.gripper": "empty",
        "robot.pose": "HOME",
        "hettich.standstill": True,
        "hettich.door": "open",
        "hettich.position": 2,
        "reader.carrier": "extended",
        "bioshake.clamp": "released",
        "bioshake.idle": True,
        "stx.handler": "idle",
        "vspin.loader": "idle",
        "stx.initialized": True,
        "vspin.initialized": True,
        "vspin.standstill": True,
    }
    return LabState(
        timestamp=NOW,
        source="local_mock",
        connection="connected",
        plate_locations={"sample": source},
        resource_states=resources | changes,
        evidence_ids=("observed-inventory",),
    )


def event(seq, kind, payload=None, **changes):
    fields = dict(
        event_id=f"mock-{seq}",
        run_id="run",
        sequence=seq,
        timestamp=NOW + timedelta(seconds=seq),
        plan_version="v1",
        source="local_mock",
        kind=kind,
        plate_id="sample",
        action_id="carry",
        payload=payload or {},
    )
    return ExecutionEvent(**(fields | changes))


def start(seq=1, source="IN_1", dest="OUT_1", mover="robot", **changes):
    return event(seq, "workcell.transfer.started", {"from": source, "to": dest, "mover": mover}, **changes)


def end(seq=2, start_id="mock-1", kind="completed", **changes):
    return event(seq, f"workcell.transfer.{kind}", {"start_event_id": start_id}, **changes)


@pytest.mark.parametrize(
    "placements,empty",
    [
        ([("P", "IN_1"), ("P", "IN_2")], []),
        ([("P", "IN_1"), ("CW", "IN_1")], []),
        ([("P", "IN_1")], ["IN_1"]),
        ([], ["OUT_1", "OUT_1"]),
        ([(" ", None)], []),
        ([("P", "HETTICH")], []),
        ([], ["STX_C1_L23"]),
    ],
)
def test_reject_contradictory_inventory(placements, empty):
    with pytest.raises(TransferError):
        inventory(placements, empty)


def test_unknown_is_distinct_from_empty():
    snapshot = state().model_copy(update={"plate_locations": {"sample": None}})
    with pytest.raises(TransferError):
        validate_transfer(snapshot, Transfer("sample", "IN_1", "OUT_1"))
    with pytest.raises(TransferError):
        validate_transfer(state(**{EMPTY: []}), Transfer("sample", "IN_1", "OUT_1"))
    with pytest.raises(TransferError):
        validate_transfer(state(), Transfer("other", "IN_1", "OUT_1"))
    fixture = LabState.model_validate_json(Path("contracts/v1/fixtures/LabState.json").read_bytes())
    with pytest.raises(TransferError, match="connection"):
        validate_transfer(fixture, Transfer("fixture-plate", "IN_1", "OUT_1"))


@pytest.mark.parametrize(
    "source,dest,mover",
    [
        ("IN_1", "BIOSHAKE", "robot"),
        ("BIOSHAKE", "HETTICH_POSITION_2", "robot"),
        ("HETTICH_POSITION_2", "READER", "robot"),
        ("READER", "STX_TRANSFER", "robot"),
        ("STX_TRANSFER", "STX_C5_L22", "stx"),
        ("STX_C1_L5", "STX_TRANSFER", "stx"),
        ("VSPIN_LOADER", "VSPIN_BUCKET_2", "vspin"),
        ("VSPIN_BUCKET_1", "VSPIN_LOADER", "vspin"),
        ("VSPIN_LOADER", "OUT_2", "robot"),
    ],
)
def test_completed_moves_are_observations_with_official_history(source, dest, mover):
    cell = Workcell("run", "v1", state(source, dest))
    begun = cell.record(start(1, source, dest, mover))
    assert cell.snapshot().plate_locations == {"sample": source}
    assert "history" not in begun.payload
    assert mover in cell.snapshot().resource_states[CLAIMS]
    done = cell.record(end())
    snapshot = cell.snapshot()
    assert snapshot.plate_locations == {"sample": dest}
    assert snapshot.resource_states[EMPTY] == [source]
    assert not snapshot.resource_states[CLAIMS]
    assert done.payload["history"] == {"plate": "sample", "from": source, "to": dest, "at": done.timestamp.isoformat()}
    assert done.payload["state"] == snapshot.model_dump(mode="json")
    assert done == ExecutionEvent.model_validate_json(done.model_dump_json())
    assert done.source == snapshot.source == "local_mock"


@pytest.mark.parametrize(
    "source,dest,mover",
    [
        ("IN_1", "STX_C1_L1", "robot"),
        ("IN_1", "VSPIN_BUCKET_1", "robot"),
        ("HETTICH_POSITION_1", "HETTICH_POSITION_2", "robot"),
        ("IN_1", "VSPIN_LOADER", "vspin"),
        ("VSPIN_BUCKET_1", "VSPIN_BUCKET_2", "vspin"),
        ("VSPIN_LOADER", "STX_C1_L1", "stx"),
        ("IN_1", "OUT_1", "invented"),
    ],
)
def test_invalid_mechanism_blocked(source, dest, mover):
    with pytest.raises(TransferError):
        validate_transfer(state(source, dest), Transfer("sample", source, dest, mover))


@pytest.mark.parametrize(
    "dest,mover,source,key,bad",
    [
        ("READER", "robot", "IN_1", "reader.carrier", "retracted"),
        ("BIOSHAKE", "robot", "IN_1", "bioshake.clamp", "secured"),
        ("OUT_1", "robot", "BIOSHAKE", "bioshake.idle", False),
        ("HETTICH_POSITION_2", "robot", "IN_1", "hettich.door", "closed"),
        ("HETTICH_POSITION_2", "robot", "IN_1", "hettich.position", 1),
        ("HETTICH_POSITION_2", "robot", "IN_1", "hettich.standstill", None),
        ("OUT_1", "robot", "IN_1", "robot.homed", False),
        ("OUT_1", "robot", "IN_1", "robot.gripper", None),
        ("OUT_1", "robot", "IN_1", "robot.pose", "NEST_READER"),
        ("STX_TRANSFER", "robot", "IN_1", "stx.handler", "busy"),
        ("STX_C1_L5", "stx", "STX_TRANSFER", "stx.initialized", False),
        ("VSPIN_LOADER", "vspin", "VSPIN_BUCKET_1", "vspin.initialized", None),
        ("VSPIN_BUCKET_1", "vspin", "VSPIN_LOADER", "vspin.standstill", False),
        ("OUT_1", "robot", "VSPIN_LOADER", "vspin.loader", "busy"),
    ],
)
def test_interlocks(dest, mover, source, key, bad):
    with pytest.raises(TransferError) as error:
        validate_transfer(state(source, dest, **{key: bad}), Transfer("sample", source, dest, mover))
    assert error.value.field == key


def test_single_arm_and_parallel_disjoint_internal_transfer():
    initial = state(**{EMPTY: ["OUT_1", "OUT_2", "STX_TRANSFER"]})
    initial.plate_locations.update({"other": "IN_2", "stored": "STX_C1_L5"})
    cell = Workcell("run", "v1", initial)
    cell.record(start())
    with pytest.raises(TransferError, match=CLAIMS):
        cell.record(start(2, "IN_2", "OUT_2", plate_id="other"))
    cell.record(start(2, "STX_C1_L5", "STX_TRANSFER", "stx", plate_id="stored", action_id="unload"))
    cell.record(end(3, "mock-2", plate_id="stored", action_id="unload"))
    cell.record(end(4))
    assert cell.snapshot().plate_locations == {"sample": "OUT_1", "other": "IN_2", "stored": "STX_TRANSFER"}


@pytest.mark.parametrize(
    "bad",
    [
        end(2, plate_id="another"),
        end(2, run_id="wrong"),
        end(2, source="platform"),
        end(2, plan_version="v2"),
        end(2, start_id="not-started"),
        end(1),
        end(2, action_id="other"),
        end(2, timestamp=NOW),
    ],
)
def test_rejected_receipt_is_atomic(bad):
    cell = Workcell("run", "v1", state())
    cell.record(start())
    before = cell.snapshot()
    with pytest.raises(TransferError):
        cell.record(bad)
    assert cell.snapshot() == before
    cell.record(end())
    with pytest.raises(TransferError):
        cell.record(end())


@pytest.mark.parametrize("loss", [end(kind="uncertain"), event(2, "connection.disconnected")])
def test_lost_outcome_invalidates_positions_and_requires_reconciliation(loss):
    cell = Workcell("run", "v1", state())
    cell.record(start())
    lost = cell.record(loss)
    assert "history" not in lost.payload
    observed = cell.snapshot()
    assert observed.plate_locations == {"sample": None}
    assert observed.resource_states[EMPTY] == []
    assert observed.resource_states["robot.pose"] is None
    with pytest.raises(TransferError):
        cell.record(start(3))
    with pytest.raises(TransferError):
        cell.record(end(3))
    actual = state("IN_2", "READER").model_copy(update={"timestamp": NOW + timedelta(seconds=3)})
    cell.record(event(3, "workcell.reconciled", {"state": actual.model_dump(mode="json")}))
    cell.record(start(4, "IN_2", "READER"))
    assert cell.snapshot().plate_locations["sample"] == "IN_2"


def test_replay_and_detached_state():
    original = state()
    cell = Workcell("run", "v1", original)
    replay = Workcell("run", "v1", original)
    for incoming in (start(), end()):
        sent = cell.record(incoming)
        assert replay.record(ExecutionEvent.model_validate_json(sent.model_dump_json())) == sent
        sent.payload["state"]["plate_locations"].clear()
    original.plate_locations.clear()
    cell.snapshot().resource_states.clear()
    assert cell.snapshot() == replay.snapshot()


def test_observed_interlock_change_during_transfer_invalidates_location():
    cell = Workcell("run", "v1", state(destination="READER"))
    cell.record(start(dest="READER"))
    cell.record(event(2, "workcell.resources.observed", {"resources": {"reader.carrier": "retracted"}}))
    assert cell.snapshot().connection == "stale"
    assert cell.snapshot().plate_locations["sample"] is None
    assert cell.snapshot().resource_states["reader.carrier"] == "retracted"
    with pytest.raises(TransferError):
        cell.record(end(3))


def test_history_uses_the_confirmed_placement_time():
    cell = Workcell("run", "v1", state())
    cell.record(start())
    receipt = {"plate": "sample", "from": "IN_1", "to": "OUT_1", "at": (NOW + timedelta(seconds=2)).isoformat()}
    data = {"start_event_id": "mock-1", "receipt": receipt}
    with pytest.raises(TransferError):
        cell.record(event(3, "workcell.transfer.completed", data | {"receipt": receipt | {"to": "IN_2"}}))
    observed = cell.record(event(3, "workcell.transfer.completed", data))
    assert observed.payload["history"] == receipt


def test_scanned_barcodes_remain_bound_to_distinct_plate_ids():
    initial = state(plate_barcodes={"sample": "scanned-A"})
    initial.plate_locations["reference"] = "IN_2"
    cell = Workcell("run", "v1", initial)
    for codes in ({"sample": "scanned-A", "reference": "scanned-A"}, {"sample": "changed"}, {"ghost": "BC"}):
        with pytest.raises(TransferError, match="plate_barcodes"):
            cell.record(event(1, "workcell.resources.observed", {"resources": {"plate_barcodes": codes}}))
    codes = {"sample": "scanned-A", "reference": "scanned-B"}
    cell.record(event(1, "workcell.resources.observed", {"resources": {"plate_barcodes": codes}}))
    cell.record(start(2))
    cell.record(end(3, "mock-2"))
    assert cell.snapshot().resource_states["plate_barcodes"] == codes


def test_ui_fixture_is_a_replayable_local_observation_stream():
    import json

    fixture = json.loads((Path(__file__).parent / "fixtures/uncertain-transfer.json").read_text())
    initial = LabState.model_validate_json(json.dumps(fixture["initial"]))
    cell = Workcell("fixture-workcell", "v1", initial)
    for data in fixture["events"]:
        observed = ExecutionEvent.model_validate_json(json.dumps(data))
        assert observed.source == "local_mock"
        assert cell.record(observed) == observed
    assert cell.snapshot().connection == "stale"
    assert cell.snapshot().plate_locations == {"fixture-carrier": None}
