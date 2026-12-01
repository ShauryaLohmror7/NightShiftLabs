"""Export only temporary SQLite fixtures into pytest's temporary repository."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from nightshift.contracts import ExecutionEvent
from nightshift.controller import export

JOB = "UNIT_TEST_JOB"
REMOTE = "UNIT_TEST_REMOTE"
STAMP = datetime(2026, 12, 1, 10, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


class Records:
    def __init__(self, path):
        self.root = path
        self.db = path / "read only #%?.db"
        self.seq = 0
        self.set_level(1)
        with sqlite3.connect(self.db) as db:
            db.executescript("""
                CREATE TABLE controller_identity(singleton INTEGER PRIMARY KEY,identity TEXT);
                CREATE TABLE controller_jobs(id TEXT,version TEXT,slug TEXT,remote TEXT,status TEXT,experiment TEXT);
                CREATE TABLE controller_events(run TEXT,seq INTEGER,body TEXT);
            """)
            db.execute("INSERT INTO controller_identity VALUES(1,?)", (json.dumps(["platform", "test-team", "sim-2"]),))
            db.execute(
                "INSERT INTO controller_jobs VALUES(?,?,?,?,?,'test-experiment')",
                (JOB, "v1", "w02-test", REMOTE, "running"),
            )

    def set_level(self, level):
        directory = self.root / "w02-test"
        directory.mkdir(exist_ok=True)
        (directory / "pyproject.toml").write_text(
            f'[project]\nname="w02-test"\n[tool.unitelabs.workflow]\ndisplay_name="Level {level}"\n'
        )
        challenges = self.root / "challenges"
        challenges.mkdir(exist_ok=True)
        shutil.copy(next((ROOT / "challenges").glob(f"level-{level}-*.md")), challenges)

    def event(self, kind, payload=None, **changes):
        self.seq += 1
        data = dict(
            event_id=f"test-{self.seq}",
            sequence=self.seq,
            run_id=JOB,
            timestamp=STAMP + timedelta(seconds=self.seq),
            plan_version="v1",
            source="platform",
            kind=kind,
            payload=payload or {},
        )
        e = ExecutionEvent(**(data | changes))
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO controller_events VALUES(?,?,?)", (JOB, self.seq, e.model_dump_json()))

    def observed(self):
        self.event("started", {"platform_run_id": REMOTE})
        self.event("RUNNING")

    def publish(self):
        return export.export_run(self.db, JOB, root=self.root)


@pytest.fixture
def records(tmp_path):
    return Records(tmp_path)


def test_original_result_reader_and_accepted_form(records):
    records.event("queued", {"workflow": "w02-test"})
    records.observed()
    form = {
        "form_id": "phase/log",
        "prompt": "OPERATOR ACTION REQUIRED: Load washed plate and enter barcode.",
        "fields_schema": {
            "type": "object",
            "properties": {
                "barcode": {"type": "string", "minLength": 1},
                "comment": {"type": "string", "default": "PRIVATE_FREE_TEXT"},
            },
            "required": ["barcode", "comment"],
        },
    }
    records.event("platform_log", {"id": "log", "at": "2026-12-01T11:00:00+01:00", "message": form["prompt"]})
    records.event("AWAITING_INPUT", {"pending_form": form})
    records.event(
        "resume_intent",
        {
            "form_id": "phase/log",
            "answers": {"barcode": "TEST-B", "comment": "PRIVATE_FREE_TEXT", "access_token": "SECRET_TEST_VALUE"},
        },
    )
    records.event("resumed", {"form_id": "phase/log"})
    records.event("operator_barcode", {"log_id": "barcode", "barcode": "TEST-B", "secret": "SECRET_TEST_VALUE"})
    observation = {
        "log_id": "read",
        "logged_at": "2026-12-01T11:01:00+01:00",
        "wavelength_nm": 492,
        "readings": {"A1": 0.005, "H12": 0.01},
        "message": "ignored",
        "access_token": "SECRET_TEST_VALUE",
    }
    records.event("reader_measurement", observation)
    result = {
        "protocol": "L1",
        "plate": "TEST-B",
        "mean": 0.0075,
        "wavelength_nm": 492,
        "readings": observation["readings"],
        "passed": False,
        "above_threshold": ["H12"],
    }
    line = "RESULT " + json.dumps(result, separators=(", ", ": "))
    records.event("reported_result", {"log_id": "result", "result": result, "message": line})
    records.event("COMPLETED", {"end_time": "2026-12-01T11:02:00+01:00"})
    original_db = records.db.read_bytes()
    path = records.publish()
    assert path == records.root / "evidence/platform/level-1" / (REMOTE + ".json")
    body = json.loads(path.read_text())
    assert body["platform_run_id"] == REMOTE and body["source"] == "platform"
    assert body["terminal_state"] == "COMPLETED" and body["scientific_verdict"] == "unverified"
    assert body["end_time"] == "2026-12-01T10:02:00Z" and body["start_time"] is None
    assert body["original_result_line"] == line and body["reported_result"] == result
    timeline = body["timeline"]
    assert [r["sequence"] for r in timeline] == sorted(r["sequence"] for r in timeline)
    assert all(r["observed_at"].endswith("Z") for r in timeline)
    assert next(t["form"] for t in timeline if "form" in t)["fields_schema"] == {
        "type": "object",
        "properties": {"barcode": {"type": "string", "minLength": 1}},
        "required": ["barcode"],
    }
    assert next(t for t in timeline if t["kind"] == "operator_answer_accepted")["answers"] == {"barcode": "TEST-B"}
    (read,) = [e for e in timeline if e["kind"] == "reader_measurement"]
    assert read["logged_at"] == "2026-12-01T10:01:00Z" and read["readings"] == observation["readings"]
    assert all(
        value not in path.read_text() for value in ("PRIVATE_FREE_TEXT", "SECRET_TEST_VALUE", "access_token", "comment")
    )
    modified = path.stat().st_mtime_ns
    records.publish()
    assert records.db.read_bytes() == original_db and path.stat().st_mtime_ns == modified
    records.event("reader_measurement", observation)  # refresh replay of the same platform log
    assert records.publish().stat().st_mtime_ns == modified
    records.event(
        "reader_measurement",
        {"log_id": "late", "WellIds": ["H12", "A1"], "Absorbances": [0.01, 0.005], "Bandwidth": 10},
    )
    assert json.loads(records.publish().read_text())["timeline"][-1]["WellIds"] == ["H12", "A1"]


@pytest.mark.parametrize(
    "bad",
    [
        "only-start",
        "different-id",
        "mixed-source",
        "mock-queue",
        "wrong-job",
        "wrong-version",
        "unsafe-path",
        "no-receipt",
    ],
)
def test_refuses_unverified_or_mixed_runs(records, bad):
    if bad == "mock-queue":
        with sqlite3.connect(records.db) as db:
            db.execute("UPDATE controller_identity SET identity=?", (json.dumps(["local_mock", "test-team", "sim-2"]),))
    if bad == "unsafe-path":
        with sqlite3.connect(records.db) as db:
            db.execute("UPDATE controller_jobs SET remote=?", ("../test",))
    if bad != "no-receipt":
        records.event("started", {"platform_run_id": "other-test" if bad == "different-id" else REMOTE})
    if bad != "only-start":
        changes = {
            "mixed-source": {"source": "replay"},
            "wrong-job": {"run_id": "other-test"},
            "wrong-version": {"plan_version": "other"},
        }
        records.event("RUNNING", **changes.get(bad, {}))
    with pytest.raises(export.ExportError):
        records.publish()
    assert not (records.root / "evidence").exists()


def test_declined_and_unmatched_answers_and_nested_result_privacy(records):
    records.set_level(5)
    records.observed()
    form = {
        "form_id": "node/log",
        "prompt": "Authorization: Bearer SECRET_TEST_VALUE",
        "fields_schema": {
            "$defs": {"Mode": {"type": "string", "enum": ["full plate", "columns 1-6"], "description": "PRIVATE"}},
            "properties": {"read_mode": {"allOf": [{"$ref": "#/$defs/Mode"}]}, "extra": {"type": "string"}},
        },
    }
    records.event("PAUSED", {"pending_form": form})
    records.event("resume_intent", {"form_id": "node/log", "answers": {"read_mode": "full plate", "extra": "PRIVATE"}})
    records.event("released", {"evidence": "PRIVATE"})
    records.event("platform_log", {"id": "auth-log", "message": "Authorization: Bearer SECRET_TEST_VALUE"})
    result = {
        "plate": "Bearer SECRET_TEST_VALUE",
        "operator_steps": [{"step": "read request", "answer": {"barcode": "TEST-B", "notes": "PRIVATE"}}],
        "unapproved": {"private": "PRIVATE"},
    }
    records.event("reported_result", {"log_id": "result", "result": result, "message": "RESULT " + json.dumps(result)})
    records.event("FAILED")
    path = records.publish()
    body = json.loads(path.read_text())
    f = next(e["form"] for e in body["timeline"] if "form" in e)
    assert f["prompt"] is None and f["fields_schema"]["properties"] == {
        "read_mode": {"type": "string", "enum": ["full plate", "columns 1-6"]}
    }
    assert "operator_answer_accepted" not in path.read_text()
    assert body["original_result_line"] is None and body["reported_result"] == {
        "operator_steps": [{"step": "read request", "answer": {"barcode": "TEST-B"}}]
    }
    assert "PRIVATE" not in path.read_text() and "SECRET_TEST_VALUE" not in path.read_text()
    assert body["scientific_verdict"] == "unverified" and body["terminal_state"] == "FAILED"


def test_missing_evidence_and_native_array_order(records):
    records.event("attached", {"platform_run_id": REMOTE})
    records.event("reader_measurement", {"log_id": "native", "WellIds": ["H12", "A1"], "Absorbances": [0.01, 0.005]})
    records.event("reader_measurement", {"log_id": "legacy", "A1": 0.004, "message": "unpublished"})
    records.event("CANCELLED", {"end_time": None})
    data = json.loads(records.publish().read_text())
    assert data["original_result_line"] is data["reported_result"] is data["end_time"] is None
    assert data["timeline"][1]["Absorbances"] == [0.01, 0.005] and data["timeline"][1]["WellIds"] == ["H12", "A1"]
    assert data["timeline"][2]["readings"] == {"A1": 0.004} and "wavelength_nm" not in data["timeline"][2]


def test_atomic_replace_and_concurrent_export(records, monkeypatch):
    records.observed()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(lambda _: records.publish(), range(2)))
    assert a == b
    previous = a.read_bytes()
    records.event("FAILED")

    def fail(*_):
        raise OSError

    monkeypatch.setattr(export.os, "replace", fail)
    with pytest.raises(OSError):
        records.publish()
    assert a.read_bytes() == previous and list(a.parent.iterdir()) == [a]


def test_list_and_missing_db_cli_are_read_only(records, capsys):
    assert export.main(["--list", "--db", str(records.db)]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"controller_run_id": JOB, "workflow_slug": "w02-test", "queue_status": "running"}
    ]
    missing = records.root / "absent.db"
    with pytest.raises(SystemExit) as exc:
        export.main([JOB, "--db", str(missing)])
    assert exc.value.code == 1 and not missing.exists()


def test_cli_exports_without_loading_credentials_or_running_platform_commands(records, monkeypatch, capsys):
    from nightshift.controller import platform

    def forbidden(*args, **kwargs):
        pytest.fail("offline exporter invoked a live dependency")

    monkeypatch.setattr(platform, "dotenv_values", forbidden)
    monkeypatch.setattr(platform.subprocess, "run", forbidden)
    monkeypatch.setattr(export, "ROOT", records.root)
    records.observed()
    assert export.main([JOB, "--db", str(records.db)]) == 0
    assert capsys.readouterr().out.strip() == f"evidence/platform/level-1/{REMOTE}.json"


@pytest.mark.parametrize(
    "level, payload",
    [
        (2, {"weighings": [{"sample_plate_g": 93, "counterweight_g": 94}], "spin": None, "mean": None}),
        (
            3,
            {
                "samples": {"S30": {"conc_ng_ml": 0.0, "cv_pct": None, "flags": ["below", "cv"]}},
                "raw": {"A": {"H12": 0.0}},
            },
        ),
        (4, {"history": [{"plate": "P1", "from": "IN_1", "to": "BIOSHAKE", "at": "2026-12-01T10:01:00Z"}]}),
        (
            5,
            {
                "operator_steps": [
                    {"step": "unload plate", "answer": {"plate_removed": True, "spill": False, "confirmed": True}}
                ]
            },
        ),
        (6, {"reads": [{"read": 4, "quick_spin": {"duration_s": 20, "speed_rpm": 1000}, "readings": {"D3": 0.0}}]}),
        (7, {"plates": [{"plate": "P5", "barcode": "TEST-B", "rates": {"H12": 0.0}}]}),
    ],
)
def test_each_published_protocol_preserves_observed_result_fields(records, level, payload):
    records.set_level(level)
    records.observed()
    line = "RESULT " + json.dumps(payload)
    records.event("reported_result", {"log_id": "log", "result": payload, "message": line})
    data = json.loads(records.publish().read_text())
    assert data["original_result_line"] == line
    assert data["reported_result"] == payload and data["level"] == level


def test_older_database_snapshot_cannot_erase_new_evidence(records):
    records.observed()
    stale = records.root / "older.db"
    shutil.copyfile(records.db, stale)
    records.event("COMPLETED")
    path = records.publish()
    with pytest.raises(export.ExportError, match="newer"):
        export.export_run(stale, JOB, root=records.root)
    assert json.loads(path.read_text())["terminal_state"] == "COMPLETED"


def test_structured_run_publication_and_register(records):
    from nightshift.contracts import ExperimentResult
    from nightshift.controller import Controller
    from nightshift.controller.observe import observe
    from nightshift.evidence import LevelRegister

    # Reuse the suite's explicit test handles; this transport performs no I/O.
    class Transport:
        source = "platform"
        assignment = ("test-team", "sim-2")
        status = "RUNNING"
        start = None
        logs = []

        def get(self, path, **_):
            if path.endswith("/logs"):
                return {"data": self.logs, "pagination": {"totalCount": len(self.logs)}}
            if path.endswith("/status"):
                return {"input": {}}
            assert path == "/runs/" + REMOTE
            return {"id": REMOTE, "name": JOB, "status": self.status, "startTime": self.start}

        def observe(self, remote, local, slug):
            return observe(self, remote, local, slug, device_set="sim-2")

        def add(self, log_id, message):
            self.logs.append({"id": log_id, "loggedAt": STAMP.isoformat(), "message": message})

    records.db.unlink()  # replace the minimal fixture schema with a real, temporary controller DB
    api = Transport()
    queue = Controller(records.db, api, lambda *_: None)
    with queue._db() as db:
        db.execute(
            "INSERT INTO controller_jobs VALUES(?,?,?,?,?,'running','started',?,NULL,NULL)",
            (JOB, "test-experiment", "v1", "w02-test", "test-revision", REMOTE),
        )
        queue._event(db, queue._job(db, JOB), "started", {"platform_run_id": REMOTE})
    register = LevelRegister(records.root / "evidence")

    def publish(report=None):
        return json.loads(
            export.export_run(records.db, JOB, root=records.root, update_register=True, verification=report).read_text()
        )

    reader = "Infinite 200 Pro - Sim 2"
    robot = "PF400 750 mm, extended reach, on rail - Sim 2"

    def emit(log_id, kind, device, when, data, **extra):
        api.add(
            log_id,
            "NIGHTSHIFT_EVENT "
            + json.dumps({"timestamp": when, "kind": kind, "device_id": device, "payload": data, **extra}),
        )

    emit(
        "start-log",
        "instrument.operation.started",
        reader,
        "2026-12-01T11:01:00+01:00",
        {"operation": "read absorbance", "private": "UNPUBLISHABLE"},
        run_id="UNPUBLISHABLE",
        source="replay",
        sequence=9999,
        action_id="read-1",
        plate_id="P1",
    )
    api.add("invalid", "NIGHTSHIFT_EVENT [PRIVATE INVALID BODY")
    emit(
        "unscoped",
        "instrument.operation.started",
        "Infinite 200 Pro - Sim 3",
        STAMP.isoformat(),
        {"operation": "extend carrier"},
    )
    emit(
        "no-state", "workcell.resources.observed", reader, STAMP.isoformat(), {"resources": {"secret": "UNPUBLISHABLE"}}
    )
    queue.tick()
    queue.tick()
    data = publish()
    assert data["start_time"] is None
    assert register.get(1)["stage"] == "executing"
    assert [r["kind"] for r in data["events"]].count("instrument.operation.started") == 1
    assert len(queue.events(JOB)) == 3
    assert b"UNPUBLISHABLE" not in records.db.read_bytes() and "PRIVATE INVALID" not in json.dumps(data)
    api.start = "2026-12-01T10:00:00Z"  # same status; startTime only just arrived
    queue.tick()
    with_start = publish()
    assert with_start["start_time"] == with_start["events"][-1]["payload"]["start_time"] == api.start
    emit(
        "movement",
        "plate.location.observed",
        robot,
        "2026-12-01T09:59:55Z",
        {"from": "IN_1", "to": "READER", "mover": "robot"},
        action_id="move",
        plate_id="P1",
    )
    emit(
        "state",
        "workcell.resources.observed",
        reader,
        STAMP.isoformat(),
        {"resources": {"reader.carrier": "extended", "secret": "UNPUBLISHABLE"}},
    )
    emit(
        "measure",
        "instrument.measurement",
        reader,
        STAMP.isoformat(),
        {"read_started_at": STAMP.isoformat(), "readings": {"A1": 0.01}, "wavelength_nm": 492},
        action_id="read-1",
        plate_id="P1",
    )
    api.status = "PAUSED"
    queue.tick()
    data = publish()
    assert register.get(1)["stage"] == "awaiting_operator"
    decoded = [ExecutionEvent.model_validate_json(json.dumps(e)) for e in data["events"]]
    assert all(e.run_id == JOB and e.source == "platform" and e.plan_version == "v1" for e in decoded)
    assert [e.sequence for e in decoded] == list(range(1, len(decoded) + 1))
    (first,) = [e for e in decoded if e.kind == "instrument.operation.started"]
    (moved,) = [e for e in decoded if e.kind == "plate.location.observed"]
    assert first.event_id != "UNPUBLISHABLE" and moved.sequence > first.sequence and moved.timestamp < first.timestamp
    assert (moved.device_id, moved.plate_id, moved.action_id, moved.timestamp.isoformat()) == (
        robot,
        "P1",
        "move",
        "2026-12-01T09:59:55+00:00",
    )
    (states,) = [e.payload["resources"] for e in decoded if e.kind == "workcell.resources.observed"]
    assert states == {"reader.carrier": "extended"}
    api.status = "COMPLETED"
    queue.tick()
    assert publish()["terminal_state"] == "COMPLETED" and register.get(1)["stage"] == "awaiting_operator"  # late RESULT
    api.add("result-log", 'RESULT {"passed":false}')
    queue.refresh(JOB)
    assert publish()["scientific_verdict"] == "unverified" and register.get(1)["stage"] == "completed"
    (measured,) = [e for e in decoded if e.kind == "instrument.measurement"]
    report = ExperimentResult(
        experiment_id="test-experiment",
        run_id=JOB,
        plan_version="v1",
        source="platform",
        run_status="completed",
        verification="failed",
        result={"passed": False},
        evidence_by_requirement={"read-all": (measured.event_id,)},
    )
    with pytest.raises(ValueError):
        publish(report.model_copy(update={"run_id": "other-job"}))
    with pytest.raises(ValueError):
        publish(report.model_copy(update={"evidence_by_requirement": {"read-all": ("unknown-event",)}}))
    assert publish(report)["scientific_verdict"] == "failed"
    old = register.get(1)
    assert old["stage"] == "verified" and old["history"][-2]["stage"] == "completed"
    queue.refresh(JOB)
    publish(report)
    assert register.get(1) == old


def test_interrupted_observations_do_not_claim_success():
    from nightshift.controller import _structured as structured

    record = {
        "device_id": "PF400 750 mm, extended reach, on rail - Sim 2",
        "timestamp": STAMP.isoformat(),
        "kind": "instrument.operation.interrupted",
        "payload": {
            "operation": "transfer plate",
            "duration_s": 0.125,
            "error_type": "TimeoutError",
            "message": "private traceback",
        },
    }
    interrupted = structured.observation(record, "sim-2")
    assert interrupted["payload"] == {"operation": "transfer plate", "duration_s": 0.125, "error_type": "TimeoutError"}
    record.update(
        kind="plate.location.uncertain",
        action_id="move",
        plate_id="plate",
        payload={"from": "IN_1", "to": "READER", "mover": "robot", "final": "READER"},
    )
    uncertain = structured.observation(record, "sim-2")
    assert uncertain["kind"] == "plate.location.uncertain"
    assert uncertain["payload"] == {"from": "IN_1", "to": "READER"}


@pytest.mark.parametrize(
    "bad",
    [
        {"timestamp": "2026-12-01"},
        {"device_id": "reader"},
        {"plate_id": "sk-private-field"},
        {"payload": {"operation": "private notes"}},
        {"kind": "unregistered.kind"},
        {"kind": "instrument.operation.completed", "payload": {"operation": "extend carrier", "duration_s": -1}},
        {
            "kind": "instrument.measurement",
            "payload": {"readings": {"A1": True}, "wavelength_nm": 492, "read_started_at": STAMP.isoformat()},
        },
        {"kind": "workcell.resources.observed", "payload": {"resources": {"reader.carrier": None}}},
    ],
)
def test_invalid_structured_observation_is_not_state(bad):
    from nightshift.controller import _structured as structured

    record = {
        "device_id": "Infinite 200 Pro - Sim 2",
        "timestamp": STAMP.isoformat(),
        "kind": "instrument.operation.started",
        "payload": {"operation": "extend carrier"},
    } | bad
    assert structured.observation(record, "sim-2") is None
