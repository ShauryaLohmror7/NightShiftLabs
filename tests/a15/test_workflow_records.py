"""Authenticated-observation shapes exercised entirely on temporary fixture records."""

import json
import sqlite3

import pytest
from nightshift.controller import Controller
from nightshift.controller import _structured as wire
from nightshift.controller.observe import observe
from nightshift.platform.levels import load_capture
from nightshift.verification._capture_inputs import capture_timeline, replay_ids
from test_export import JOB, REMOTE, Records

NOW = "2026-12-01T10:01:00Z"
PLACED = "2026-12-01T10:00:58Z"
STX = "STX110-HCBT - Sim 2"
ROBOT = "PF400 750 mm, extended reach, on rail - Sim 2"
HETTICH = "SBS 300 Robotic - Sim 2"
SERVICE = "00000000-0000-4000-8000-000000000001"  # offline connector fixture, never a run ID
BENCH = "w05-lights-out"
KINETIC = "w07-kinetic-read"
FIVE = "w08-five-plates"
CURVE = "w04-standard-curve"


def event(kind, payload, device=None, plate=None, action=None):
    row = {"kind": kind, "timestamp": NOW, "payload": payload}
    if device:
        row["device_id"] = device
    if plate:
        row["plate_id"] = plate
    if action:
        row["action_id"] = action
    return row


def publish(tmp_path, slug, level, rows, *, rejected=0):
    fixtures = Records(tmp_path)
    fixtures.set_level(level)
    (tmp_path / "w02-test").rename(tmp_path / slug)
    manifest = tmp_path / slug / "pyproject.toml"
    manifest.write_text(manifest.read_text().replace("w02-test", slug))
    fixtures.db.unlink()
    lines = [
        {"id": f"fixture-log-{i}", "loggedAt": NOW, "message": r if isinstance(r, str) else wire.PREFIX + json.dumps(r)}
        for i, r in enumerate(rows)
    ]

    class Transport:
        source = "platform"
        assignment = ("test-team", "sim-2")

        def get(self, path, **_):
            if path == f"/runs/{REMOTE}/logs":
                return {"data": lines, "pagination": {"totalCount": len(lines)}}
            assert path == f"/runs/{REMOTE}"
            return {"id": REMOTE, "name": JOB, "status": "RUNNING"}

        def observe(self, remote, local, workflow):
            return observe(self, remote, local, workflow, device_set=self.assignment[1])

    queue = Controller(fixtures.db, Transport(), lambda *_: None)
    with queue._db() as db:
        db.execute(
            "INSERT INTO controller_jobs VALUES(?,?,?,?,?,'running','started',?,NULL,NULL)",
            (JOB, "fixture", "v1", slug, "fixture", REMOTE),
        )
        queue._event(db, queue._job(db, JOB), "started", {"platform_run_id": REMOTE})
    queue.tick()
    before = queue.events(JOB)
    queue.tick()
    assert queue.events(JOB) == before
    path = fixtures.publish()
    capture = json.loads(path.read_text())
    ids = replay_ids(capture, capture_timeline(capture))  # A14's actual replay and evidence checks
    imported = load_capture(path, level)  # B01's canonical importer at 03b886c
    assert (
        imported["run_id"] == JOB
        and imported["events"] == capture["events"]
        and imported["verification"] == "unverified"
    )
    assert len(set(ids.values())) == len(ids)
    assert len({r["log_id"] for r in capture["timeline"] if "log_id" in r}) == len(lines) - rejected
    assert "private addition" not in json.dumps(capture)
    with sqlite3.connect(fixtures.db) as db:
        assert all("private addition" not in b for (b,) in db.execute("SELECT body FROM controller_events"))
    return capture


def test_bench_service_binding_receipt_and_failed_transfer(tmp_path):
    route = {"plate": "P1", "from": "VSPIN_LOADER", "to": "VSPIN_BUCKET_1", "mover": "vspin"}
    receipt = {**{k: route[k] for k in ("plate", "from", "to")}, "at": PLACED}
    start = event("workcell.transfer.started", route, SERVICE, "P1", "P1-loader-bucket")
    start["timestamp"] = "2026-12-01T10:00:55Z"
    start["event_id"] = "private addition"
    done = event(
        "workcell.transfer.completed",
        {**route, "receipt": receipt, "start_event_id": "private addition"},
        SERVICE,
        "P1",
        "P1-loader-bucket",
    )
    rows = [
        event(
            "operator.setup.confirmed",
            {
                "barcode": "x123",
                "placements": {"P1": "IN_1", "CW": "IN_2"},
                "resources": {"robot.gripper": "empty", "robot.pose": "SAFE_IN_1"},
            },
            plate="P1",
            action="verify-inputs",
        ),
        start,
        done,
        event(
            "instrument.operation.completed",
            {"operation": "load bucket from Access2 stage", "duration_s": 0.1},
            SERVICE,
        ),
        event(
            "workcell.transfer.uncertain",
            {**route, "start_event_id": "private addition", "error_type": "TimeoutError"},
            SERVICE,
            "P1",
            "P1-loader-bucket",
        ),
        event(
            "workcell.transfer.completed",
            {**route, "receipt": {**receipt, "to": "OUT_1"}, "discard-marker": True},
            SERVICE,
            "P1",
            "bad-receipt",
        ),
        event(
            "workcell.transfer.completed",
            {**route, "receipt": receipt, "discard-marker": True},
            "00000000-0000-4000-8000-000000000002",
            "P1",
            "unbound",
        ),
    ]
    data = publish(tmp_path, BENCH, 4, rows, rejected=2)
    events = {e["kind"]: e for e in data["events"]}
    assert events["action.requested"]["payload"]["emitted_kind"] == "workcell.transfer.started"
    placed = events["plate.location.observed"]
    assert placed["device_id"] == SERVICE and placed["timestamp"] == PLACED
    assert placed["payload"]["emitted_at"] == NOW and placed["payload"]["emitted_kind"] == "workcell.transfer.completed"
    assert "state" not in events["workcell.transfer.uncertain"]["payload"]


def test_kinetic_logical_roles_post_inventory_and_unknown(tmp_path):
    route = {"from": "STX_TRANSFER", "to": "STX_C1_L1", "mover": "stx"}
    rows = [
        event(
            "workcell.inventory.confirmed",
            {"plate_locations": {"P1": "IN_1", "CW": "IN_2"}, "balanced_pair": ["P1", "CW"], "barcode": "p123"},
            plate="P1",
            action="setup",
        ),
        event(
            "workcell.transfer.started",
            {"mover": "stx", "reserved": ["stx", "STX_TRANSFER", "STX_C1_L1"]},
            "stx",
            "P1",
            "transfer-1",
        ),
        event(
            "workcell.transfer.completed",
            {**route, "plate_locations": {"P1": "STX_C1_L1", "CW": "IN_2"}, "resources": {}},
            "stx",
            "P1",
            "transfer-1",
        ),
        event("workcell.transfer.uncertain", {"requires_reconciliation": True}, "stx", "P1", "transfer-2"),
        event("workcell.transfer.completed", {**route, "plate_locations": {"P1": None}}, "stx", "P1", "transfer-3"),
        event("temperature.observed", {"celsius": 17.625}, "hettich", action="prewarm"),
        event("temperature.observed", {"celsius": 36.625}, "hettich", action="prewarm"),
        event(
            "measurement.observed",
            {"started_at": PLACED, "readings": {"A1": 0.009}, "wavelength_nm": 492},
            "reader",
            "P1",
            "read-3",
        ),
        event("timing.missed", {"target": PLACED, "read_started": False}, "reader", "P1", "read-4"),
        event(
            "timing.observed", {"target": PLACED, "read_started": True, "offset_s": -0.123}, "reader", "P1", "read-3"
        ),
    ]
    data = publish(tmp_path, KINETIC, 6, rows)
    by = {r["kind"]: r for r in data["timeline"]}
    assert by["plate.location.observed"]["plate_locations"] == {"P1": "STX_C1_L1"}
    assert by["plate.location.observed"]["device_id"] == "stx"
    assert "to" not in by["action.requested"]
    assert by["workcell.transfer.uncertain"]["plate_locations"] == {"P1": None}
    assert [r["action_id"] for r in data["timeline"] if r["kind"] == "plate.location.observed"] == ["transfer-1"]
    assert [r["celsius"] for r in data["timeline"] if r["kind"] == "temperature.observed"] == [17.625, 36.625]
    assert by["timing.missed"]["read_started"] is False
    assert by["timing.observed"]["offset_s"] == -0.123


def test_five_plate_scoped_internal_move_and_science(tmp_path):
    route = {"from": "STX_C1_L1", "to": "STX_TRANSFER", "mover": "stx"}
    rows = [
        event(
            "workcell.inventory.confirmed",
            {
                "plate_locations": {"P1": "STX_C1_L1", "CW": "IN_1"},
                "plate_barcodes": {"P1": "x1"},
                "evidence": "private addition",
            },
            action="setup",
        ),
        event("plate.location.observed", route, STX, "P1", "move-1"),
        event(
            "workcell.transfer.completed",
            {
                **route,
                "receipt": {"plate": "P1", "from": route["from"], "to": route["to"], "at": PLACED},
                "plate_locations": {"P1": "STX_TRANSFER", "CW": "IN_1"},
            },
            STX,
            "P1",
            "move-1",
        ),
        event(
            "plate.read.observed",
            {"read": "read_2", "wavelength_nm": 492, "at": PLACED, "readings": {"H12": 0.123456}},
            "Infinite 200 Pro - Sim 2",
            "P1",
        ),
        event(
            "instrument.temperature.observed",
            {
                "started_at": PLACED,
                "reached_at": NOW,
                "temperatures": [
                    {"at": PLACED, "celsius": 12.5},
                    {"at": NOW, "celsius": 36.75, "note": "private addition"},
                ],
            },
            HETTICH,
        ),
        event(
            "plate.spin.observed",
            {
                "partner": "CW",
                "position": "HETTICH_POSITION_1",
                "started_at": PLACED,
                "ended_at": NOW,
                "settings": {"target_speed": 1600, "time_at_speed": True, "brake_cutoff_speed": 50},
            },
            HETTICH,
            "P1",
        ),
        event(
            "workcell.resources.observed",
            {"resources": {"hettich.temperature_celsius": 36.75, "hettich.temperature_at": NOW}},
            HETTICH,
        ),
        event("workcell.transfer.uncertain", {**route, "plate_locations": {"P1": None}}, STX, "P1", "move-2"),
        event("connection.stale", {"requires_reconciliation": True, "resources": ["stx", "STX_TRANSFER"]}),
    ]
    data = publish(tmp_path, FIVE, 7, rows)
    by = {r["kind"]: r for r in data["timeline"]}
    assert by["plate.spin.observed"]["settings"]["time_at_speed"] is True
    assert by["instrument.temperature.observed"]["temperatures"] == [
        {"at": PLACED, "celsius": 12.5},
        {"at": NOW, "celsius": 36.75},
    ]
    assert by["plate.read.observed"]["read"] == "read_2"
    assert by["plate.read.observed"]["readings"] == {"H12": 0.123456}


def test_curve_labels_remain_independent_of_helper_arrival(tmp_path):
    measurement = {"readings": {"A1": 0.9876}, "wavelength_nm": 492}
    phases = [
        "CURVE_READ " + json.dumps({**measurement, "read": label, "at": at, "plate": "x123"})
        for label, at in (("B", NOW), ("A", PLACED))
    ]
    rows = [
        *phases,
        event("instrument.measurement", {**measurement, "read_started_at": NOW}, "Infinite 200 Pro - Sim 2"),
        'CURVE_WAIT {"plate":"x123","elapsed_s":120.0002}',
        'OPERATOR_READ_CHOICE {"plate":"x123","read":"B"}',
        'CURVE_READ {"read":"discard-marker","plate":"private addition"}',
    ]
    data = publish(tmp_path, CURVE, 3, rows, rejected=1)
    b, a = [r for r in data["timeline"] if r["kind"] == "curve.read"]
    assert [(b["read"], b["at"]), (a["read"], a["at"])] == [("B", NOW), ("A", PLACED)]
    assert b["measurement_log_id"] == "fixture-log-2" and "measurement_log_id" not in a


@pytest.mark.parametrize(
    "record,slug",
    [
        (
            event("measurement.observed", {"started_at": NOW, "wavelength_nm": 492, "readings": {"A1": 0}}, "reader"),
            FIVE,
        ),
        (event("temperature.observed", {"celsius": False}, "hettich"), KINETIC),
        (event("timing.observed", {"target": NOW, "read_started": False}, "reader"), KINETIC),
        (event("plate.location.observed", {"from": "IN_1", "to": "READER", "mover": "stx"}, STX, "P1", "x"), FIVE),
        (event("workcell.inventory.confirmed", {"plate_locations": {"P1": "STX_C1_L1", "CW": "STX_C1_L1"}}), FIVE),
        (
            event("workcell.transfer.completed", {"from": "IN_1", "to": "READER", "mover": "robot"}, ROBOT, "P1", "x"),
            FIVE,
        ),
        (
            event(
                "plate.read.observed",
                {"at": NOW, "read": "read_1", "readings": {"A1": 1}, "wavelength_nm": 492},
                "Infinite 200 Pro - Sim 3",
                "P1",
            ),
            FIVE,
        ),
    ],
)
def test_unsubstantiated_records(record, slug):
    assert wire.observation(record, "sim-2", slug) is None


def test_b01_wire_and_twin_consume_the_export(tmp_path):
    import os
    import shutil
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    dependencies = Path(os.environ.get("A15_TWIN_DEPS", root / "web/node_modules")).resolve()
    tsx = dependencies / ".bin/tsx"
    if not tsx.is_file():
        pytest.skip("B01 web dependencies needed for the TypeScript twin test")
    route = {"mover": "stx", "from": "STX_TRANSFER", "to": "STX_C1_L1"}
    rows = [
        event("workcell.transfer.started", {"mover": "stx", "reserved": ["stx"]}, "stx", "P1", "transfer-1"),
        event(
            "workcell.transfer.completed",
            {**route, "plate_locations": {"P1": "STX_C1_L1"}, "resources": {}},
            "stx",
            "P1",
            "transfer-1",
        ),
        event("workcell.transfer.uncertain", {"requires_reconciliation": True}, "stx", "P1", "transfer-2"),
    ]
    publish(tmp_path, KINETIC, 6, rows)
    (tmp_path / "node_modules").symlink_to(dependencies, target_is_directory=True)
    shutil.copytree(root / "web/src/workcell", tmp_path / "web/src/workcell")
    client = tmp_path / "web/src/client"
    client.mkdir()
    shutil.copy(root / "web/src/client/wire.ts", client)
    schema = tmp_path / "contracts/v1"
    schema.mkdir(parents=True)
    shutil.copy(root / "contracts/v1/schema.json", schema)
    script = shutil.copy(root / "tests/a15/workflow_twin.ts", tmp_path)
    capture = tmp_path / "evidence/platform/level-6" / (REMOTE + ".json")
    subprocess.run(["node", "--import", "tsx", script, capture], cwd=tmp_path, check=True)


@pytest.mark.parametrize(
    "kind,role,slug,payload",
    [
        (
            "device.shake.completed",
            "BioShake 3000-T elm - Sim 2",
            BENCH,
            {"started_at": PLACED, "ended_at": NOW, "duration_s": 60, "speed_rpm": 500, "acceleration_s": 5},
        ),
        (
            "device.spin.completed",
            "Microplate Centrifuge - Sim 2",
            BENCH,
            {
                "started_at": PLACED,
                "ended_at": NOW,
                "duration_s": 30,
                "speed_rpm": 1000,
                "acceleration": 1.0,
                "deceleration": 1.0,
                "bucket_1": "P1",
                "bucket_2": "CW",
            },
        ),
        (
            "device.read.completed",
            "Infinite 200 Pro - Sim 2",
            BENCH,
            {"started_at": PLACED, "readings": {"H12": 0.001}, "wavelength_nm": 492},
        ),
        (
            "device.operation.completed",
            "hettich",
            KINETIC,
            {
                "started_at": PLACED,
                "ended_at": NOW,
                "settings": {"target_rcf": 300, "target_speed": 1600, "rcf_mode": True, "time_at_speed": True},
            },
        ),
        (
            "device.operation.completed",
            "hettich",
            KINETIC,
            {"started_at": PLACED, "reached_at": NOW, "target_celsius": 37.0},
        ),
        (
            "plate.spin.observed",
            "Microplate Centrifuge - Sim 2",
            FIVE,
            {
                "started_at": PLACED,
                "ended_at": NOW,
                "duration_s": 20,
                "speed_rpm": 1000,
                "partner": "CW",
                "bucket": "VSPIN_BUCKET_1",
            },
        ),
    ],
)
def test_phase_receipt_round_trip(kind, role, slug, payload):
    row = event(kind, {**payload, "note": "private addition"}, role, "P1", "phase")
    projected = wire.observation(row, "sim-2", slug)
    assert projected["payload"] == payload and projected["device_id"] == role
    assert wire.observation(projected, "sim-2", slug) == projected


def test_conflicting_read_values_and_duplicate_times_have_no_link(tmp_path):
    reader = "Infinite 200 Pro - Sim 2"

    def raw(at, value):
        return event(
            "instrument.measurement", {"read_started_at": at, "wavelength_nm": 492, "readings": {"A1": value}}, reader
        )

    def labeled(at, label, value):
        return "CURVE_READ " + json.dumps(
            {"plate": "x", "at": at, "read": label, "wavelength_nm": 492, "readings": {"A1": value}}
        )

    data = publish(
        tmp_path,
        CURVE,
        3,
        [raw(PLACED, 0.12), labeled(PLACED, "A", 0.13), raw(NOW, 0.01), raw(NOW, 0.01), labeled(NOW, "B", 0.01)],
    )
    assert all("measurement_log_id" not in row for row in data["timeline"])
