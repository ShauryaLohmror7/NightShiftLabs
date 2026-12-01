"""Synthetic A15 export shapes kept in memory; no DB, tenant, or published run file."""

import json
from copy import deepcopy

import pytest

from nightshift.evidence import ArtifactArchive
from nightshift.verification import record_capture_verification, verify_capture
from shared.library.science import WELLS


def capture(level, observations, reported):
    line = "RESULT " + json.dumps(reported) if reported is not None else None
    rows = [{"kind": "remote_identity", "receipt": "started"}, {"kind": "run_state", "status": "RUNNING"},
            *deepcopy(observations)]
    if reported is not None:
        rows.append({"kind": "reported_result", "result": deepcopy(reported), "original_line": line, "log_id": "result"})
    result_sequence = len(rows) if reported is not None else None
    rows.append({"kind": "run_state", "status": "COMPLETED"})
    for i, row in enumerate(rows, 1):
        row.update(sequence=i, observed_at="2026-12-01T10:00:00Z")
    return dict(schema_version="1", source="platform", platform_run_id="fixture-remote", level=level,
                workflow_slug="w02-fixture", team_name="fixture", device_set="sim-2", start_time=None, end_time=None,
                scientific_verdict="unverified", workflow_status="COMPLETED", terminal_state="COMPLETED",
                reported_result=deepcopy(reported), original_result_line=line, result_sequence=result_sequence,
                timeline=rows)


def wash_capture():
    raw = dict(dict.fromkeys(WELLS, 0.005), H12=0.101)
    observations = [{"kind": "operator_barcode", "barcode": "F1", "log_id": "scan"},
                    {"kind": "reader_measurement", "readings": raw, "wavelength_nm": 492, "log_id": "read"}]
    result = dict(protocol="L1", plate="F1", readings=raw, mean=0.006, above_threshold=["H12"], passed=False,
                  wavelength_nm=492)
    return capture(1, observations, result)


def test_failed_wash_can_be_verified_and_stale_result_detected():
    c = wash_capture()
    doc = verify_capture(c)
    assert (doc["scientific_verdict"], doc["assay_passed"]) == ("passed", False)
    assert doc["recomputed"]["mean"] == 0.006
    # Change independent measurement only. Returned summary and acquisition must both be checked.
    c["timeline"][3]["readings"]["H12"] = 0.005
    current = verify_capture(c)
    assert (current["scientific_verdict"], current["assay_passed"]) == ("failed", True)
    assert {r["check"] for r in current["checks"] if r["verdict"] == "failed"} == {
        "readings", "mean", "above_threshold", "passed",
    }
    assert current["recomputed"]["mean"] == 0.005


def test_native_reader_order_and_missing_evidence():
    c = wash_capture()
    row = c["timeline"][3]
    values = row.pop("readings")
    row["WellIds"] = list(reversed(values))
    row["Absorbances"] = [values[w] for w in row["WellIds"]]
    row["Wavelength"] = row.pop("wavelength_nm")
    assert verify_capture(c)["scientific_verdict"] == "passed"
    del row["Wavelength"]
    assert verify_capture(c)["scientific_verdict"] == "unverified"
    c["timeline"].remove(row)
    report = verify_capture(c)
    assert report["scientific_verdict"] == "unverified" and report["assay_passed"] is None


def test_archive_is_bound_to_inputs_and_repeats_are_idempotent(tmp_path):
    c = wash_capture()
    archive = ArtifactArchive(tmp_path)
    a = record_capture_verification(c, archive)
    assert record_capture_verification(c, archive) == a
    c["timeline"][3]["readings"]["A1"] = 0.006
    b = record_capture_verification(c, archive)
    assert b["receipt"]["sha256"] != a["receipt"]["sha256"]
    assert b["report"]["capture_sha256"] != a["report"]["capture_sha256"]
    assert [doc["report"]["scientific_verdict"] for _, doc in archive.read("fixture-remote")] == ["passed", "failed"]
    assert c["scientific_verdict"] == "unverified"


@pytest.mark.parametrize("change", [{"source":"local_mock"}, {"terminal_state":"FAILED"}, {"result_sequence":1}])
def test_bad_provenance_or_inconsistent_index_is_rejected(change):
    with pytest.raises(ValueError):
        verify_capture(wash_capture() | change)


def with_replay(c):
    c = deepcopy(c)
    c.update(controller_run_id="local-job", experiment_id="exp", plan_version="v2", events=[])
    for i, row in enumerate(c["timeline"], 1):
        meta = {"sequence", "observed_at", "kind", "timestamp", "device_id", "action_id", "plate_id"}
        payload = {k: deepcopy(v) for k, v in row.items() if k not in meta}
        c["events"].append(dict(schema_version="1", event_id=f"id-{i}", run_id="local-job", sequence=i,
                                source="platform", plan_version="v2", kind=row["kind"],
                                timestamp=row.get("timestamp",row["observed_at"]),
                                payload={**payload, "controller_sequence": row["sequence"]},
                                **{k: row.get(k) for k in ("device_id","action_id","plate_id")}))
    return c


def test_a15_wire_report_references_only_matching_observations():
    from nightshift.contracts import ExperimentResult

    c = with_replay(wash_capture())
    report = ExperimentResult.model_validate_json(json.dumps(verify_capture(c)["experiment_result"]))
    assert (report.run_id, report.experiment_id, report.plan_version) == ("local-job", "exp", "v2")
    assert report.verification == "passed" and report.result["passed"] is False
    assert {id for ids in report.evidence_by_requirement.values() for id in ids} == {"id-3", "id-4"}
    c["events"][3]["payload"]["readings"]["A1"] = 0.125
    with pytest.raises(ValueError, match="replay disagree"):
        verify_capture(c)


def accepted(**answers):
    return {"kind": "operator_answer_accepted", "answers": answers}


def measured(values, minute=0, plate=None):
    from datetime import UTC, datetime, timedelta

    at = (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(minutes=minute)).isoformat()
    obs = dict(kind="instrument.measurement", readings=values, wavelength_nm=492, read_started_at=at,
               timestamp=at, device_id="Infinite 200 Pro - Sim 2")
    if plate is not None:
        obs["plate_id"] = plate
    return obs


def test_balance_stop_and_incomplete_spin_settings():
    obs = [accepted(barcode="B"), *[accepted(sample_plate_g=94, counterweight_g=90) for _ in range(3)]]
    result = dict(protocol="L2", plate="B", weighings=[e["answers"] for e in obs[1:]], spin=None,
                  wavelength_nm=492, readings={}, mean=None)
    assert verify_capture(capture(2, obs, result))["scientific_verdict"] == "passed"
    raw = dict.fromkeys(WELLS, 0.1)
    masses = accepted(sample_plate_g=94, counterweight_g=92)
    result.update(spin={"rcf":1000}, weighings=[masses["answers"]], readings=raw, mean=0.1)
    report = verify_capture(capture(2, [obs[0], masses, measured(raw)], result))
    assert report["scientific_verdict"] == "unverified" and report["recomputed"]["mean"] == 0.1
    result["mean"] = 1
    assert verify_capture(capture(2, [obs[0], masses, measured(raw)], result))["scientific_verdict"] == "failed"


def test_curve_verifies_operator_selection_from_two_independent_measurements():
    from nightshift.verification.advanced import CURVE_LAYOUT
    from shared.library.science import standard_curve_result

    a = dict.fromkeys(WELLS, 1)
    for w, x in CURVE_LAYOUT.standards.items():
        a[w] = 1 + x/10
    b = {w: 2*v for w,v in a.items()}
    result = standard_curve_result("B", a, b, CURVE_LAYOUT, protocol="L3", agreement_limit_pct=5,
                                   cv_limit_pct=20, read_choice="B")
    obs = [accepted(barcode="B"), measured(b, 3), measured(a, 0), accepted(read="B")]
    # Controller can receive an earlier measurement late.
    assert verify_capture(with_replay(capture(3, obs, result)))["scientific_verdict"] == "passed"
    assert verify_capture(capture(3, obs[:-1], result))["scientific_verdict"] == "unverified"
    obs[-1] = accepted(read="A")
    assert verify_capture(capture(3, obs, result))["scientific_verdict"] == "failed"


def test_robotic_plate_mean_verified_even_if_loader_history_is_missing():
    raw = dict.fromkeys(WELLS, 0.1)
    result = dict(protocol="L4", plate="B", readings=raw, history=[], mean=0.1)
    report = verify_capture(capture(4, [accepted(barcode="B"), measured(raw)], result))
    assert report["scientific_verdict"] == "unverified" and report["recomputed"]["mean"] == 0.1
    result["mean"] = 1
    assert verify_capture(capture(4, [accepted(barcode="B"), measured(raw)], result))["scientific_verdict"] == "failed"


def test_manual_subset_comes_from_accepted_read_mode():
    raw = dict.fromkeys((w for w in WELLS if int(w[1:]) <= 6), 0.25)
    obs = [accepted(barcode="F", initials="QA", read_mode="columns 1-6", lid_removed=True),
           measured(raw), accepted(plate_removed=True, spill=False)]
    result = dict(protocol="L5", plate="F", initials="QA", read_mode="columns 1-6", wavelength_nm=492, readings=raw,
                  mean=0.25, carrier=[], carrier_retracted=True, operator_steps=[{"answer": obs[0]["answers"]}, {"answer": obs[2]["answers"]}], spill=False)
    report = verify_capture(capture(5, obs, result))
    assert report["scientific_verdict"] == "unverified" and report["recomputed"]["mean"] == 0.25
    result["read_mode"] = "full plate"
    assert verify_capture(capture(5, obs, result))["scientific_verdict"] == "failed"


def test_kinetic_slope_uses_actual_read_starts_and_detects_spoofed_rate():
    times = [0, 4.5, 10, 15.5, 20]
    reads = [measured(dict.fromkeys(WELLS, m/100), m) for m in times]
    result = dict(protocol="L6", plate="F", prewarm={}, mix={}, settle_spin={}, history=[],
                  reads=[dict(read=i, at=r["timestamp"], readings=r["readings"]) for i,r in enumerate(reads, 1)],
                  rates=dict.fromkeys(WELLS,0.01), mean_rate=0.01)
    report = verify_capture(capture(6, [accepted(barcode="F"), *reads], result))
    assert report["scientific_verdict"] == "unverified" and report["recomputed"]["mean_rate"] == 0.01
    result["reads"][1]["at"] = reads[0]["timestamp"]
    result["rates"]["A1"] = 0.011
    report = verify_capture(capture(6, [accepted(barcode="F"), *reads], result))
    assert {r["check"] for r in report["checks"] if r["verdict"] == "failed"} == {"read_2.at", "rates"}


def test_five_plate_no_result_driven_assignment():
    obs = [accepted(**{f"barcode_{i}": f"sample-{i}" for i in range(1,6)})]
    plates = []
    for i in range(1,6):
        label = f"P{i}"
        a = measured(dict.fromkeys(WELLS, 0), i, label)
        b = measured(dict.fromkeys(WELLS, i), i+10, label)
        obs.extend([b,a])
        plates.append(dict(plate=label, barcode=f"sample-{i}", read_1={"at":a["timestamp"], "readings":a["readings"]},
                           read_2={"at":b["timestamp"], "readings":b["readings"]}, rates=dict.fromkeys(WELLS,i/10), mean_rate=i/10))
    result = dict(protocol="L7", plates=plates, history=[], started_at="", ended_at="", makespan_s=0)
    report = verify_capture(capture(7, obs, result))
    assert report["scientific_verdict"] == "unverified"
    assert [report["recomputed"][f"P{i}.mean_rate"] for i in range(1,6)] == [0.1,0.2,0.3,0.4,0.5]
    del obs[1]["plate_id"]
    report = verify_capture(capture(7, obs, result))
    assert report["scientific_verdict"] == "unverified"
    assert any("plate identities" in v["reason"] for v in report["checks"])


def test_cli_outputs_a15_report_and_archives_original_snapshot(tmp_path, monkeypatch, capsys):
    import sys
    from nightshift.contracts import ExperimentResult
    from nightshift.verification import __main__

    path = tmp_path / "unit-test-export.json"
    original = json.dumps(with_replay(wash_capture()))
    path.write_text(original)
    archive = tmp_path / "archive"
    monkeypatch.setattr(sys, "argv", ["verify", str(path), "--archive", str(archive), "--experiment-result"])
    __main__.main()
    sent = ExperimentResult.model_validate_json(capsys.readouterr().out)
    [(receipt, saved)] = ArtifactArchive(archive).read("fixture-remote")
    assert receipt["kind"] == "scientific.verification" and sent.verification == "passed"
    assert saved["report"]["experiment_result"] == sent.model_dump(mode="json")
    assert saved["capture"] == json.loads(original) and path.read_text() == original


@pytest.mark.parametrize("level", range(1,8))
def test_no_reported_result_never_claims_verified(level):
    c = with_replay(capture(level, [], None))
    check = verify_capture(c)
    assert check["scientific_verdict"] == check["experiment_result"]["verification"] == "unverified"


def test_repeated_waiting_snapshot_remains_unverified():
    c = wash_capture()
    c["workflow_status"], c["terminal_state"] = "RUNNING", None
    c["timeline"][-1]["status"] = "RUNNING"
    assert verify_capture(with_replay(c))["scientific_verdict"] == "unverified"
