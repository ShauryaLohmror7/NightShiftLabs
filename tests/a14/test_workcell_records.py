"""Harvest actual SDK phase emissions from the reviewed local instrument fixtures."""

import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from nightshift.verification.local_workcell import verify_local_workcell

ROOT = Path(__file__).resolve().parents[2]


def fixture_module(monkeypatch, slug, filename):
    monkeypatch.syspath_prepend(str(ROOT / slug / "src"))
    spec = importlib.util.spec_from_file_location(slug.replace("-", "_") + "_fixture", ROOT / slug / "tests" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def changed(recording):
    return [c["check"] for c in verify_local_workcell(recording)["checks"] if c["verdict"] != "passed"]


@pytest.fixture
async def kinetic_run(monkeypatch, tmp_path):
    module = fixture_module(monkeypatch, "w07-kinetic-read", "test_kinetic_read.py")
    lab = module.lab.__wrapped__(monkeypatch)
    from unitelabs.sdk.automate.audit import Audit as SDKReport

    for name in ("flush", "flush_workspace"):
        monkeypatch.setattr(SDKReport, name, AsyncMock())
    await module.run.__wrapped__(lab, monkeypatch, tmp_path)()
    return dict(level=6, device_set="sim-8", source="local_mock", records=lab.events(), result=lab.results()[0])


@pytest.fixture
async def five_run(monkeypatch, tmp_path, caplog):
    module = fixture_module(monkeypatch, "w08-five-plates", "conftest.py")
    lab = module.run_fixture.__wrapped__(monkeypatch, tmp_path, caplog)
    result = await lab.run()
    records = [
        json.loads(r.getMessage()[len(module.PREFIX) :])
        for r in caplog.records
        if r.getMessage().startswith(module.PREFIX)
    ]
    return dict(level=7, device_set="sim-4", source="local_mock", records=records, result=result)


def test_kinetic_phase_observations(kinetic_run):
    report = verify_local_workcell(kinetic_run)
    assert report["scientific_verdict"] == "passed", changed(kinetic_run)
    assert report["recomputed"]["mean_rate"] == pytest.approx(0.0485)
    assert len(report["recomputed"]["history"]) == 37
    assert len(report["recomputed"]["rates"]) == 96
    assert all(c["evidence_paths"] for c in report["checks"] if c["check"] != "protocol")


def test_five_plate_observations(five_run):
    report = verify_local_workcell(five_run)
    assert report["scientific_verdict"] == "passed", changed(five_run)
    assert len(report["recomputed"]["history"]) == 65
    for i in range(1, 6):
        assert len(report["recomputed"][f"P{i}.rates"]) == 96
    assert all(c["evidence_paths"] for c in report["checks"] if c["check"] != "protocol")


def a15_export(monkeypatch, recording, *, slug=None, accepted_forms=()):
    """Use the production export builder on a mock event snapshot; open no database."""
    from datetime import UTC, datetime

    from nightshift.contracts import ExecutionEvent
    from nightshift.controller import export
    from nightshift.verification.local_workcell import SLUGS

    job = dict(
        id="fixture-job",
        remote="fixture-run",
        experiment="fixture",
        version="v1",
        slug=slug or SLUGS[recording["level"]],
    )
    received = datetime(2026, 12, 1, 23, tzinfo=UTC)
    events = []

    def emit(kind, payload, timestamp=received, **ids):
        n = len(events) + 1
        events.append(
            ExecutionEvent(
                event_id=f"fixture-{n}",
                sequence=n,
                kind=kind,
                source="platform",
                run_id=job["id"],
                plan_version="v1",
                timestamp=timestamp,
                payload=payload,
                **ids,
            )
        )

    emit("started", {"platform_run_id": job["remote"]})
    for i, answers in enumerate(accepted_forms):
        form_id = f"form-{i}"
        properties = {k: {"type": "string" if isinstance(v, str) else "number"} for k, v in answers.items()}
        form = dict(form_id=form_id, prompt="Fixture prompt", fields_schema={"properties": properties})
        emit("PAUSED", {"pending_form": form})
        emit("resume_intent", {"form_id": form_id, "answers": answers})
        emit("resumed", {"form_id": form_id})
    for i, r in enumerate(recording["records"]):
        ids = {k: r[k] for k in ("device_id", "plate_id", "action_id") if k in r}
        emit(
            r["kind"],
            {**r["payload"], "log_id": f"log-{i}", "received_at": received.isoformat()},
            datetime.fromisoformat(r["timestamp"]),
            **ids,
        )
    result = recording["result"]
    emit("reported_result", dict(result=result, message="RESULT " + json.dumps(result), log_id="result"))
    emit("COMPLETED", {})
    monkeypatch.setattr(export, "read_run", lambda *_: (job, "fixture", recording["device_set"], events[0], events[1:]))
    return export.build_export(None, job["id"], ROOT)


@pytest.mark.parametrize("fixture", ["kinetic_run", "five_run"])
def test_a15_export_replays_original_observation_ids(request, monkeypatch, fixture):
    from nightshift.verification import verify_capture

    data = a15_export(monkeypatch, request.getfixturevalue(fixture))
    report = verify_capture(data)
    assert report["scientific_verdict"] == "passed", [c for c in report["checks"] if c["verdict"] != "passed"]
    refs = report["experiment_result"]["evidence_by_requirement"]
    prefix = "P1." if data["level"] == 7 else ""
    lookup = {e["event_id"]: e for e in data["events"]}
    assert all(lookup[key]["kind"] not in {"reported_result", "run_state"} for ids in refs.values() for key in ids)
    assert {lookup[key]["kind"] for key in refs[prefix + "rates"]} == (
        {"measurement.observed"} if data["level"] == 6 else {"plate.read.observed", "instrument.measurement"}
    )


def test_stale_wells_temperature_and_spin_fields(kinetic_run):
    case = deepcopy(kinetic_run)
    for record in case["records"]:
        p = record["payload"]
        if record.get("action_id") == "read-2" and record["kind"] == "measurement.observed":
            p["readings"]["A1"] += 0.125
        if record["kind"] == "temperature.observed" and p["celsius"] >= 36.5:
            p["celsius"] = 36.4
        if record.get("action_id") == "settle-spin" and "settings" in p:
            p["settings"]["target_rcf"] = 301
    report = verify_local_workcell(case)
    failed = {c["check"] for c in report["checks"] if c["verdict"] == "failed"}
    assert {
        "rates",
        "mean_rate",
        "read_2.readings",
        "prewarm",
        "prewarm.stream",
        "settle_spin",
        "settle_spin.protocol",
    } <= failed


def test_five_plate_tamper_and_missing_evidence(five_run):
    case = deepcopy(five_run)
    report = case["result"]
    report["makespan_s"] += 1
    report["history"][1], report["history"][2] = report["history"][2], report["history"][1]
    report["plates"][0]["quick_spin"]["partner"] = "P4"
    report["plates"][4]["rates"]["H12"] += 0.001
    assert {"makespan_s", "history", "P1.quick_spin", "P5.rates"} <= set(changed(case))

    case = deepcopy(five_run)
    case["records"] = [r for r in case["records"] if r["kind"] != "plate.spin.observed"]
    partial = verify_local_workcell(case)
    assert partial["scientific_verdict"] == "unverified"
    assert any(c["check"] == "P5.settle_spin" and c["verdict"] == "unverified" for c in partial["checks"])
    assert "P5.rates" in partial["recomputed"]


@pytest.fixture
async def bench_run(monkeypatch, tmp_path):
    from shared.utils import evidence

    module = fixture_module(monkeypatch, "w05-lights-out", "test_local_entrypoint.py")
    # Use UUID-shaped mock service IDs so A15 can bind each ID to the helper's
    # successful model-specific command. The device checks still run normally.
    monkeypatch.delenv("LIGHTS_OUT_TEST_ENGINE", raising=False)
    rig_factory = module.rig.__wrapped__(monkeypatch, tmp_path)
    rig = next(rig_factory)
    try:
        by_id = {f"00000000-0000-4000-8000-{i:012d}": role for i, role in enumerate(rig.svc, 1)}
        inventory = [(module.workcell.device(role), [key]) for key, role in by_id.items()]
        monkeypatch.setitem(module.devices._cache, "devices", inventory)
        client = module.reader.Client()
        client.get_service.side_effect = lambda key: rig.svc[by_id[key]]
        client.list_devices.return_value[0].server_uuids = [k for k, role in by_id.items() if role == "robot"]
        monkeypatch.setattr(evidence, "get_logger", module.workcell.get_logger)
        await rig.run()
        return dict(level=4, device_set="sim-7", source="local_mock", records=rig.events(), result=rig.results()[0])
    finally:
        rig_factory.close()


def test_bench_export_compares_every_internal_and_arm_transfer(bench_run, monkeypatch):
    from nightshift.verification import verify_capture

    data = a15_export(monkeypatch, bench_run)
    report = verify_capture(data)
    assert report["scientific_verdict"] == "passed", [c for c in report["checks"] if c["verdict"] != "passed"]
    assert report["recomputed"]["mean"] == 0.140625
    assert len(report["recomputed"]["history"]) == 10
    case = deepcopy(bench_run)
    case["result"]["history"].pop(2)
    assert "history" in changed(case)


def test_unfinished_capture_retains_observed_move_and_interruption():
    from nightshift.verification import verify_capture
    from test_capture import capture, with_replay

    move = dict(
        kind="plate.location.observed",
        plate_id="P1",
        **{"from": "IN_1", "to": "BIOSHAKE"},
        timestamp="2026-12-01T10:00:00Z",
    )
    interrupted = dict(
        kind="instrument.operation.interrupted",
        operation="prewarm and observe temperature",
        device_id="SBS 300 Robotic - Sim 2",
        timestamp="2026-12-01T10:00:00Z",
        error_type="ValueError",
    )
    data = capture(6, [move, {**move, "emitted_kind": "workcell.transfer.completed"}, interrupted], None)
    data["workflow_status"] = data["terminal_state"] = data["timeline"][-1]["status"] = "FAILED"
    report = verify_capture(with_replay(data))
    assert report["scientific_verdict"] == "unverified" and len(report["recomputed"]["observed_moves"]) == 1
    assert report["experiment_result"]["evidence_by_requirement"]["observed_moves"] == ["id-3", "id-4"]
    assert report["recomputed"]["interrupted_operations"][0]["error_type"] == "ValueError"
    assert "prewarm" not in report["recomputed"] and "rates" not in report["recomputed"]


def test_independent_soak_replay_uses_actual_clocks():
    from nightshift.verification.soak import verify_soak_timing

    original = json.loads((ROOT / ".brain/handoffs/A08-level6-realtime-soak.json").read_bytes())
    report = verify_soak_timing(original)
    assert report["source"] == "local_mock"
    assert (report["timing_verdict"], report["scientific_verdict"]) == ("passed", "unverified")
    assert report["completed_moves"] == 37 and report["native_phase_overlap_s"] == pytest.approx(61.961717)
    assert max(map(abs, report["read_window_errors_s"])) == pytest.approx(0.002583)
    original["reads"][2]["at"] = original["reads"][1]["at"]
    tampered = verify_soak_timing(original)
    assert tampered["timing_verdict"] == "failed"
    assert any(
        c["check"] == "read_3.window" and c["evidence_paths"] == ["#/reads/0", "#/reads/2"] and c["verdict"] == "failed"
        for c in tampered["checks"]
    )


def test_moved_window_and_stale_helper_link_fail(five_run):
    case = deepcopy(five_run)
    sample = next(r for r in case["records"] if r["kind"] == "plate.read.observed")
    sample["payload"]["readings"]["A1"] += 0.125
    report = verify_local_workcell(case)
    assert any(
        c["check"] == "acquisition" and c["verdict"] == "failed" and len(c["evidence_paths"]) == 2
        for c in report["checks"]
    )
    case = deepcopy(five_run)
    for r in case["records"]:
        if r["kind"] == "plate.spin.observed" and "settings" in r["payload"] and r["plate_id"] == "P1":
            from datetime import datetime, timedelta

            for key in ("started_at", "ended_at"):
                at = datetime.fromisoformat(r["payload"][key]) - timedelta(seconds=300)
                r["payload"][key] = at.isoformat()
    failed = set(changed(case))
    assert {"P1.settle_window", "P1.paired_spin"} <= failed


def test_matching_report_and_measurements_still_fail_a_missed_window(five_run):
    from datetime import datetime, timedelta

    plate = five_run["result"]["plates"][-1]
    read = next(
        r
        for r in five_run["records"]
        if r["kind"] == "plate.read.observed" and r["plate_id"] == "P5" and r["payload"]["read"] == "read_2"
    )
    old = read["payload"]["at"]
    late = (datetime.fromisoformat(plate["read_1"]["at"]) + timedelta(seconds=661)).isoformat()
    (raw,) = [
        r
        for r in five_run["records"]
        if r["kind"] == "instrument.measurement" and r["payload"]["read_started_at"] == old
    ]
    read["payload"]["at"] = raw["payload"]["read_started_at"] = plate["read_2"]["at"] = late
    report = verify_local_workcell(five_run)
    assert any(c["check"] == "P5.read_2.window" and c["verdict"] == "failed" for c in report["checks"])
    assert report["recomputed"]["P5.read_2.at"] == late


def test_lost_transfer_receipt_and_sensor_samples_keep_partial_result(kinetic_run):
    data = deepcopy(kinetic_run)
    logs = data["records"]
    index = next(
        i for i, r in enumerate(logs) if r["kind"] == "workcell.transfer.completed" and r["device_id"] == "stx"
    )
    del logs[index]
    data["records"] = [r for r in logs if r["kind"] != "temperature.observed"]
    report = verify_local_workcell(data)
    assert report["scientific_verdict"] == "unverified"
    missing = {c["check"] for c in report["checks"] if c["verdict"] == "unverified"}
    assert {"history", "prewarm.stream"} <= missing
    assert len(report["recomputed"]["rates"]) == 96


def test_orphan_read_keeps_its_label_without_fitting_a_rate(five_run):
    case = deepcopy(five_run)
    missing = next(
        r
        for r in case["records"]
        if r["kind"] == "plate.read.observed" and r["plate_id"] == "P3" and r["payload"]["read"] == "read_1"
    )
    missing_at = missing["payload"]["at"]
    case["records"] = [
        r
        for r in case["records"]
        if r is not missing
        and not (r["kind"] == "instrument.measurement" and r["payload"]["read_started_at"] == missing_at)
    ]
    report = verify_local_workcell(case)
    assert report["scientific_verdict"] == "unverified"
    observed = report["recomputed"]
    assert "P3.rates" not in observed and "P3.read_1.readings" not in observed
    assert len(observed["P3.read_2.readings"]) == len(observed["P4.rates"]) == 96


def test_exported_report_flags_timestamp_tamper_with_original_controller_ids(kinetic_run, monkeypatch):
    from nightshift.verification import verify_capture
    from datetime import datetime, timedelta

    claim = kinetic_run["result"]["reads"][1]["quick_spin"]
    claim["ended_at"] = (datetime.fromisoformat(claim["ended_at"]) + timedelta(microseconds=1)).isoformat()
    capture = a15_export(monkeypatch, kinetic_run)
    report = verify_capture(capture)
    assert report["scientific_verdict"] == "failed"
    (finding,) = [c for c in report["checks"] if c["check"] == "quick-spin-2" and c["verdict"] == "failed"]
    (source,) = [e for e in capture["events"] if e["event_id"] in finding["event_ids"]]
    assert source["kind"] == "device.operation.completed"
    assert source["payload"]["ended_at"] != claim["ended_at"]


@pytest.mark.parametrize(("level", "clock"), [(6, "real"), (7, "virtual")])
def test_retained_recordings_resolve_each_evidence_pointer(level, clock):
    import gzip

    path = ROOT / ".brain" / "handoffs" / f"A14-level{level}-{clock}-clock-recording.json.gz"
    recording = json.loads(gzip.decompress(path.read_bytes()))
    untouched = deepcopy(recording)
    report = verify_local_workcell(recording)
    assert recording == untouched
    assert (report["source"], report["scientific_verdict"]) == ("local_mock", "passed")
    for check in report["checks"]:
        if check["check"] == "protocol":
            continue
        assert check["evidence_paths"]
        for path in check["evidence_paths"]:
            item = recording
            for key in path.removeprefix("#/").split("/"):
                item = item[int(key)] if isinstance(item, list) else item[key]
            assert item is not None
    if level == 6:
        # Even two successful real-clock mock runs cannot supply each other's evidence.
        recording["soak"] = json.loads((ROOT / ".brain/handoffs/A08-level6-realtime-soak.json").read_bytes())
        mixed = verify_local_workcell(recording)
        assert mixed["scientific_verdict"] == "failed"
        assert {c["check"] for c in mixed["checks"] if c["verdict"] == "failed"} == {
            "soak.same_reads",
            "soak.same_moves",
        }


def test_running_pair_reports_observed_reads_before_result(five_run, monkeypatch):
    from nightshift.verification import verify_capture
    from test_capture import capture, with_replay

    exported = a15_export(monkeypatch, five_run)
    rows = []
    for row in exported["timeline"]:
        if row["kind"] not in {"remote_identity", "run_state"}:
            rows.append(row)
        if row["kind"] == "plate.read.observed" and row["plate_id"] == "P2" and row["read"] == "read_1":
            break
    data = capture(7, rows, None)
    data["workflow_status"] = data["timeline"][-1]["status"] = "RUNNING"
    data["terminal_state"] = None
    report = verify_capture(with_replay(data))
    assert report["scientific_verdict"] == "unverified"
    for label in ("P1", "P2"):
        assert len(report["recomputed"][label + ".read_1"]["readings"]) == 96
        assert label + ".rates" not in report["recomputed"]
        (window,) = [c for c in report["checks"] if c["check"] == label + ".settle_window"]
        assert window["verdict"] == "passed" and len(window["event_ids"]) == 3
