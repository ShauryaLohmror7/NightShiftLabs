"""Full-duration clock model. The instrument fixture keeps its own physical inventory."""

from datetime import datetime
from itertools import pairwise
from pathlib import Path

import pytest

from shared.library.science import WELLS

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("arm_seconds", [18, 30])
async def test_long_path(run_fixture, arm_seconds):
    fixture = run_fixture
    fixture.robot_seconds = arm_seconds
    result = await fixture.run()
    assert result.keys() == {"protocol", "plates", "history", "started_at", "ended_at", "makespan_s"}
    assert result["protocol"] == "L7"
    assert result["started_at"] == fixture.first_command
    assert result["ended_at"] == result["history"][-1]["at"]
    assert (
        result["makespan_s"]
        == (datetime.fromisoformat(result["ended_at"]) - datetime.fromisoformat(result["started_at"])).total_seconds()
    )
    assert 0 < result["makespan_s"] < 3600
    assert len(fixture.clock.waits) > 0
    assert result["history"] == fixture.history
    assert fixture.locations == fixture.initial
    assert [row["plate"] for row in result["plates"]] == [f"P{i}" for i in range(1, 6)]
    for i, plate in enumerate(result["plates"], 1):
        assert set(plate) == {
            "plate",
            "barcode",
            "slot",
            "settle_spin",
            "quick_spin",
            "read_1",
            "read_2",
            "rates",
            "mean_rate",
        }
        assert plate["barcode"] == f"compound-{i}" and plate["slot"] == f"STX_C1_L{i}"
        a, b = (datetime.fromisoformat(plate[key]["at"]) for key in ("read_1", "read_2"))
        assert 0 <= (a - datetime.fromisoformat(plate["settle_spin"]["ended_at"])).total_seconds() <= 300
        assert 540 <= (b - a).total_seconds() <= 660
        assert plate["quick_spin"]["partner"] != plate["plate"]
        assert plate["settle_spin"]["partner"] != plate["plate"]
        assert set(plate["rates"]) == set(WELLS)
        elapsed = (b - a).total_seconds() / 60
        assert plate["rates"]["H12"] == pytest.approx((i + 95 / 1000) / elapsed)
        assert plate["mean_rate"] == pytest.approx((i + 47.5 / 1000) / elapsed)
        assert set(plate["read_1"]) == set(plate["read_2"]) == {"at", "readings"}
        assert set(plate["settle_spin"]) == {"started_at", "ended_at", "position", "partner", "settings"}
        assert set(plate["quick_spin"]) == {"started_at", "ended_at", "bucket", "partner", "speed_rpm", "duration_s"}
        assert plate["settle_spin"]["settings"] == dict(
            rcf=300, target_speed=1600, runtime_s=60, ramp=9, brake=9, time_at_speed=True, brake_cutoff_speed=50
        )
        assert (plate["quick_spin"]["speed_rpm"], plate["quick_spin"]["duration_s"]) == (1000, 20)
        for key, prefix, field in [
            ("settle_spin", "HETTICH_POSITION", "position"),
            ("quick_spin", "VSPIN_BUCKET", "bucket"),
        ]:
            record = plate[key]
            index = int(record[field].rsplit("_", 1)[1]) - 1
            pair = (record["partner"], plate["plate"]) if index else (plate["plate"], record["partner"])
            assert (prefix, pair, record["started_at"], record["ended_at"]) in fixture.spins
        slot, h, v = plate["slot"], plate["settle_spin"]["position"], plate["quick_spin"]["bucket"]
        route = [
            slot,
            "STX_TRANSFER",
            h,
            "READER",
            "STX_TRANSFER",
            slot,
            "STX_TRANSFER",
            "VSPIN_LOADER",
            v,
            "VSPIN_LOADER",
            "READER",
            "STX_TRANSFER",
            slot,
        ]
        moves = [entry for entry in result["history"] if entry["plate"] == plate["plate"]]
        assert [(entry["from"], entry["to"]) for entry in moves] == list(pairwise(route))
        assert (
            moves[4]["at"]
            <= moves[5]["at"]
            <= plate["quick_spin"]["started_at"]
            < plate["quick_spin"]["ended_at"]
            <= plate["read_2"]["at"]
        )
        for j, well in enumerate(WELLS):
            assert plate["read_1"]["readings"][well] == pytest.approx(i / 100)
            assert plate["read_2"]["readings"][well] == pytest.approx(i / 100 + i + j / 1000)
            assert plate["rates"][well] == pytest.approx((i + j / 1000) / elapsed)
    assert all(set(entry) == {"plate", "from", "to", "at"} for entry in result["history"])
    times = [entry["at"] for entry in result["history"]]
    assert times == sorted(times)
    assert fixture.forms == 1 and len(fixture.temps) == 4 and len(fixture.spins) == 6
    observations = fixture.events("workcell.transfer.completed")
    assert [event["payload"]["receipt"] for event in observations] == fixture.history
    assert len({event["action_id"] for event in observations}) == len(fixture.history) == 65
    assert not fixture.events("workcell.transfer.uncertain")
    reads = [(e["plate_id"], e["payload"]["read"]) for e in fixture.events("plate.read.observed")]
    assert len(set(reads)) == len(reads) == 10
    assert reads.index(("P3", "read_1")) < reads.index(("P1", "read_2"))
    assert reads.index(("P5", "read_1")) < reads.index(("P4", "read_2"))


@pytest.mark.parametrize("fault", ["slot", "robot"])
async def test_unknown_transfer_never_projects_destination(run_fixture, fault):
    from unitelabs.sdk.core.error import OutcomeUnknownError

    lab = run_fixture
    lab.fault = fault
    with pytest.raises(OutcomeUnknownError):
        await lab.run()
    (event,) = lab.events("workcell.transfer.uncertain")
    assert event["plate_id"] == "P1" and event["payload"]["plate_locations"]["P1"] is None
    assert all(item["action_id"] != event["action_id"] for item in lab.events("workcell.transfer.completed"))
    assert lab.events("connection.stale")
    assert not lab.spins and not lab.read_count
    assert not any(r.getMessage().startswith("RESULT ") for r in lab.caplog.records)


async def test_unreached_temperature_denies_spin(run_fixture):
    lab = run_fixture
    lab.fault = "cold"
    with pytest.raises(RuntimeError, match="Temperature stream ended"):
        await lab.run()
    assert not lab.spins and not lab.history and not lab.events("plate.spin.observed")


async def test_duplicate_barcode_blocks_before_device_setup(run_fixture):
    lab = run_fixture
    lab.sorted_barcodes[-1] = lab.sorted_barcodes[0]
    with pytest.raises(ValueError, match="barcode"):
        await lab.run()
    assert lab.forms == 1 and lab.first_command is None


async def test_late_acquisition_refuses_success(run_fixture):
    lab = run_fixture
    lab.read_delay = 160
    with pytest.raises(RuntimeError, match="outside"):
        await lab.run()
    assert not any(r.getMessage().startswith("RESULT ") for r in lab.caplog.records)


@pytest.mark.parametrize(
    ("offset", "lower", "upper", "valid"),
    [
        (0, 0, 300, True),
        (300, 0, 300, True),
        (300.000001, 0, 300, False),
        (539.999999, 540, 660, False),
        (540, 540, 660, True),
        (660, 540, 660, True),
        (660.000001, 540, 660, False),
    ],
)
def test_inclusive_read_windows(offset, lower, upper, valid):
    from datetime import UTC, timedelta
    from w08_five_plates.clock import check_window

    origin = datetime(2026, 1, 1, tzinfo=UTC)
    args = ((origin + timedelta(seconds=offset)).isoformat(), origin.isoformat(), lower, upper)
    if valid:
        check_window(*args)
    else:
        with pytest.raises(RuntimeError, match="outside"):
            check_window(*args)


async def test_loader_moved_but_answer_lost(run_fixture):
    from unitelabs.sdk.core.error import OutcomeUnknownError

    lab = run_fixture
    lab.fault = "bucket"
    with pytest.raises(OutcomeUnknownError):
        await lab.run()
    (event,) = lab.events("workcell.transfer.uncertain")
    assert lab.locations["P1"] == "VSPIN_BUCKET_1"  # Known only to the fixture's independent plant.
    assert event["payload"]["plate_locations"]["P1"] is None
    assert event["payload"]["from"] == "VSPIN_LOADER" and event["payload"]["to"] == "VSPIN_BUCKET_1"
    assert not any(e["action_id"] == event["action_id"] for e in lab.events("workcell.transfer.completed"))
    assert [s[0] for s in lab.spins] == ["HETTICH_POSITION"] * 2


async def test_new_temperature_observation_required_at_spin_start(run_fixture):
    lab = run_fixture
    lab.fault = "cooled"
    with pytest.raises(RuntimeError, match="Temperature stream ended"):
        await lab.run()
    assert lab.locations["P1"] == "HETTICH_POSITION_1" and lab.locations["P2"] == "HETTICH_POSITION_2"
    assert len(lab.temps) == 2 and not lab.spins and not lab.door_open


async def test_delayed_second_read_uses_actual_start_not_scheduled_time(run_fixture, monkeypatch):
    from shared.steps import reader

    lab = run_fixture
    measure = reader._helpers.measure

    async def delayed(*args):
        if lab.occupied("READER") == "P1" and lab.read_count.get("P1") == 1:
            lab.clock.advance(125)
        return await measure(*args)

    monkeypatch.setattr(reader._helpers, "measure", delayed)
    with pytest.raises(RuntimeError, match="outside"):
        await lab.run()
    events = [e for e in lab.events("plate.read.observed") if e["plate_id"] == "P1"]
    assert len(events) == 2 and lab.locations["P1"] == "STX_C1_L1"
    assert (
        datetime.fromisoformat(events[1]["payload"]["at"]) - datetime.fromisoformat(events[0]["payload"]["at"])
    ).total_seconds() > 660
    assert not any(r.getMessage().startswith("RESULT ") for r in lab.caplog.records)


async def test_concurrent_robot_claim_is_exclusive(monkeypatch, run_fixture):
    import asyncio
    from shared.steps import robot
    from shared.steps.robot.routing import TransferError
    from w08_five_plates.cell import Cell, SLOTS

    lab = run_fixture
    cell = Cell.from_barcodes({p: f"barcode-{p}" for p in SLOTS})
    cell.resources.update({"robot.homed": True, "stx.handler": "idle", "vspin.loader": "idle"})
    entered, finish = asyncio.Event(), asyncio.Event()

    async def carry(device, reservation, **_):
        entered.set()
        await finish.wait()
        return {"plate": "CW", "from": "IN_1", "to": "STX_TRANSFER", "at": lab.clock.now().isoformat()}

    monkeypatch.setattr(robot, "transfer_plate", carry)
    task = asyncio.create_task(cell.move("CW", "STX_TRANSFER"))
    await entered.wait()
    try:
        # Valid endpoints, occupied source, but the arm is busy and the reservation has not committed.
        assert cell.locations["CW"] == "IN_1"
        with pytest.raises(TransferError, match="available resources"):
            await cell.move("CW", "VSPIN_LOADER")
    finally:
        finish.set()
        await task
    assert cell.locations["CW"] == "STX_TRANSFER" and cell.resources["workcell.claims"] == []
    cell.connection = "stale"
    with pytest.raises(TransferError, match="connected"):
        await cell.move("CW", "IN_1")


async def test_live_wait_uses_elapsed_time():
    from datetime import timedelta
    from time import monotonic
    from w08_five_plates import clock

    start = monotonic()
    target = clock.now() + timedelta(milliseconds=20)
    await clock.wait_until(target)
    assert clock.now() >= target and monotonic() - start >= 0.019


@pytest.mark.parametrize("prefix", ["HETTICH_POSITION", "VSPIN_BUCKET"])
def test_balance_requires_two_known_occupants_in_opposite_positions(prefix, monkeypatch):
    from w08_five_plates.cell import Cell, SLOTS

    monkeypatch.setenv("DEVICE_SET", "sim-4")
    cell = Cell.from_barcodes({p: p for p in SLOTS})
    cell.locations["P1"] = f"{prefix}_1"
    with pytest.raises(ValueError):
        cell.verify_pair(("P1", "CW"), prefix)
    cell.locations["CW"] = f"{prefix}_2"
    cell.verify_pair(("P1", "CW"), prefix)
    with pytest.raises(ValueError):
        cell.verify_pair(("P1", "P1"), prefix)


async def test_rates_use_individual_observed_delays_inside_window(run_fixture, monkeypatch):
    from shared.steps import reader

    lab = run_fixture
    measure = reader._helpers.measure

    async def delayed(*args):
        if lab.occupied("READER") == "P1" and lab.read_count.get("P1") == 1:
            lab.clock.advance(17.25)
        return await measure(*args)

    monkeypatch.setattr(reader._helpers, "measure", delayed)
    result = await lab.run()
    plate = result["plates"][0]
    elapsed = (
        datetime.fromisoformat(plate["read_2"]["at"]) - datetime.fromisoformat(plate["read_1"]["at"])
    ).total_seconds()
    assert 541 + 17.25 <= elapsed <= 660
    assert plate["rates"]["A1"] == pytest.approx(60 / elapsed)
    assert plate["mean_rate"] == pytest.approx((1 + 47.5 / 1000) * 60 / elapsed)


async def test_owned_robot_tickets_are_valid_wire_receipts(run_fixture, monkeypatch):
    import json

    monkeypatch.syspath_prepend(str(REPO_ROOT))
    from nightshift.contracts import ExecutionEvent, LabState
    from shared.steps import robot
    from shared.steps.robot.routing import Transfer

    dispatch = robot.transfer_plate
    sequences = []

    async def audited(device, reservation, **kwargs):
        event = ExecutionEvent.model_validate_json(json.dumps(reservation))
        snapshot = LabState.model_validate_json(json.dumps(event.payload["state"]))
        move = Transfer(event.plate_id, event.payload["from"], event.payload["to"])
        assert snapshot.evidence_ids[-1] == event.event_id
        claims = set(snapshot.resource_states["workcell.claims"])
        assert move.resources <= claims <= move.resources | {"hettich"}
        if claims - move.resources:
            assert "hettich" not in move.resources
        assert snapshot.plate_locations[event.plate_id] == move.source
        assert move.destination in snapshot.resource_states["workcell.empty_locations"]
        sequences.append(event.sequence)
        return await dispatch(device, reservation, **kwargs)

    monkeypatch.setattr(robot, "transfer_plate", audited)
    result = await run_fixture.run()
    assert sequences == sorted(set(sequences))
    assert len(run_fixture.events("plate.location.observed")) == len(result["history"])
