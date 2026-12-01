"""Recompute the L2 RESULT from A03 workflow logs exported by A15, with a fully offline bench."""

import json
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from itertools import pairwise

import pytest

from nightshift.controller import _structured as wire
from nightshift.verification import verify_capture
from test_workcell_records import ROOT, a15_export, fixture_module

SLUG = "w03-spin-down"
SPIN = "hettich.spin.completed"
HISTORICAL = ROOT / "evidence/platform/level-2/1c2a016f-1b7e-45af-b524-b15af25438e6.json"


@pytest.fixture
def harvest(monkeypatch, tmp_path, caplog):
    module = fixture_module(monkeypatch, SLUG, "test_spin_down.py")
    bench = module.bench.__wrapped__(monkeypatch, tmp_path, caplog)
    accepted = []
    weigh = module.balance.ask_operator

    async def accept(*args, **kwargs):
        answer = await weigh(*args, **kwargs)
        accepted.append(answer.model_dump())
        return answer

    monkeypatch.setattr(module.balance, "ask_operator", accept)

    async def run(masses, *, recovery=False):
        bench.masses.extend(masses)
        if recovery:
            bench.faults.append(module.defined_fault("MaxCyclesPassedError"))
        await module.workflow.spin_down_flow.fn()
        (result,) = module.results(caplog)
        records = [r for msg in caplog.messages if (r := wire.log_record(msg, None, SLUG))]
        data = dict(level=2, device_set="sim-4", records=records, result=result)
        return data, accepted

    return run


def report(monkeypatch, data, forms):
    exported = a15_export(monkeypatch, data, slug=SLUG, accepted_forms=forms)
    return verify_capture(exported), exported


def failures(doc):
    return {c["check"] for c in doc["checks"] if c["verdict"] == "failed"}


@pytest.mark.parametrize("recovery", [False, True])
async def test_exact_balance_and_closed_spin_path(harvest, monkeypatch, recovery):
    # First weighing fails; second is exactly 2 g apart in decimal.
    data, forms = await harvest([(19.5, 16), (16.1, 14.1)], recovery=recovery)
    doc, export = report(monkeypatch, data, forms)
    assert doc["scientific_verdict"] == doc["experiment_result"]["verification"] == "passed", doc["checks"]
    expected = dict(
        rcf=1000,
        runtime_s=120,
        ramp=9,
        brake=9,
        time_at_speed=True,
        brake_cutoff_speed=50,
        max_cycles_acknowledged=recovery,
    )
    assert doc["recomputed"]["spin"] == expected
    assert doc["recomputed"]["mean"] == pytest.approx(0.0475)
    assert len(doc["recomputed"]["readings"]) == 96
    assert len(doc["recomputed"]["weighings"]) == 2
    assert len(doc["recomputed"]["spin_attempts"]) == 1 + recovery
    assert (doc["recomputed"]["spin_acknowledgement"] is not None) == recovery
    ids = {e["event_id"]: e["kind"] for e in export["events"]}
    refs = doc["experiment_result"]["evidence_by_requirement"]
    assert [ids[key] for key in refs["spin"]] == [SPIN]
    assert [ids[key] for key in refs["weighings"]] == ["operator_answer_accepted"] * 2
    assert [ids[key] for key in refs["mean"]] == ["instrument.measurement"]


@pytest.mark.parametrize(
    ("field", "value", "attempt", "alter_result", "expected"),
    [
        ("runtime", 119, -1, False, {"spin", "spin.attempt_2.settings"}),
        ("runtime", 119, -1, True, {"spin.attempt_2.settings"}),
        ("target_speed", 2931, 0, False, {"spin.attempt_1.settings"}),
        ("rcf_mode", False, -1, False, {"spin.attempt_2.settings"}),
        ("radius", 103, 0, False, {"spin.attempt_1.settings"}),
    ],
)
async def test_settings_conflicts_even_if_result_agrees(
    harvest, monkeypatch, field, value, attempt, alter_result, expected
):
    data, forms = await harvest([(20, 20)], recovery=True)
    receipt = next(r for r in data["records"] if r["kind"] == SPIN)
    receipt["payload"]["attempts"][attempt]["settings"][field] = value
    if alter_result:
        data["result"]["spin"]["runtime_s"] = value
    doc, _ = report(monkeypatch, data, forms)
    assert failures(doc) == expected
    assert doc["scientific_verdict"] == "failed"


async def test_conflicting_path_and_independent_measurement(harvest, monkeypatch):
    data, forms = await harvest([(20, 20)], recovery=True)
    data["result"]["spin"]["max_cycles_acknowledged"] = False
    read = next(r for r in data["records"] if r["kind"] == "instrument.measurement")
    read["payload"]["readings"]["A1"] += 0.096
    doc, _ = report(monkeypatch, data, forms)
    assert failures(doc) == {"spin", "readings", "mean"}
    assert doc["recomputed"]["mean"] == pytest.approx(0.0485)


async def test_receipt_multiplicity_and_missing_or_wrong_device(harvest, monkeypatch):
    data, forms = await harvest([(20, 20)])
    receipt = next(r for r in data["records"] if r["kind"] == SPIN)
    extra = deepcopy(receipt)
    extra["payload"]["attempts"][0]["settings"]["target_rcf"] = 900
    data["records"].append(extra)
    doc, _ = report(monkeypatch, data, forms)
    assert doc["scientific_verdict"] == "failed" and failures(doc) == {"spin"}
    assert len(next(c["event_ids"] for c in doc["checks"] if c["check"] == "spin")) == 2
    data["records"].pop()
    receipt["device_id"] = "SBS 300 Robotic - Sim 2"
    doc, _ = report(monkeypatch, data, forms)
    assert doc["scientific_verdict"] == "unverified" and "spin" not in doc["recomputed"]


async def test_three_failed_weighings_stop(harvest, monkeypatch):
    data, forms = await harvest([(42, 39), (40, 42.01), (40, 37.999)])
    doc, _ = report(monkeypatch, data, forms)
    assert doc["scientific_verdict"] == "passed" and doc["recomputed"]["spin"] is None
    assert doc["recomputed"]["readings"] == {} and doc["recomputed"]["mean"] is None
    # Operator masses independently select the stop case even if RESULT changes.
    altered = deepcopy(data)
    altered["result"]["spin"] = {"rcf": 1000}
    assert failures(report(monkeypatch, altered, forms)[0]) == {"spin"}


async def test_stop_conflicts_with_a_retained_completion(harvest, monkeypatch):
    data, forms = await harvest([(20, 20)])
    for i in range(3):
        if i:
            forms.append({})
        forms[i].update(sample_plate_g=20, counterweight_g=17)
    pairs = [{"sample_plate_g": 20, "counterweight_g": 17}] * 3
    data["result"].update(weighings=pairs, spin=None, readings={}, mean=None)
    data["records"] = [r for r in data["records"] if r["kind"] == SPIN]
    doc, export = report(monkeypatch, data, forms)
    assert doc["scientific_verdict"] == "failed" and failures(doc) == {"stop"}
    evidence = doc["experiment_result"]["evidence_by_requirement"]["stop"]
    assert {e["kind"] for e in export["events"] if e["event_id"] in evidence} == {SPIN, "operator_answer_accepted"}


def test_historical_platform_spin_remains_unverified():
    doc = verify_capture(json.loads(HISTORICAL.read_bytes()))
    assert doc["scientific_verdict"] == "unverified" and doc["recomputed"]["mean"] == pytest.approx(
        0.0040750706375378394
    )
    assert len(doc["recomputed"]["readings"]) == 96
    assert {c["check"] for c in doc["checks"] if c["verdict"] != "passed"} == {"spin"}
    assert "spin" not in doc["recomputed"]


async def test_receipt_conflicts_with_helper_path_and_read_order(harvest, monkeypatch):
    data, forms = await harvest([(20, 20)])
    receipt = next(r for r in data["records"] if r["kind"] == SPIN)
    ack = deepcopy(
        next(
            r
            for r in data["records"]
            if r["kind"] == "instrument.operation.completed"
            and r["payload"]["operation"] == "configure and spin to standstill"
        )
    )
    ack["payload"]["operation"] = "acknowledge rotor cycle limit"
    data["records"].append(ack)
    read = next(r for r in data["records"] if r["kind"] == "instrument.measurement")
    read["payload"]["read_started_at"] = (
        datetime.fromisoformat(receipt["timestamp"]) - timedelta(seconds=1)
    ).isoformat()
    doc, _ = report(monkeypatch, data, forms)
    assert failures(doc) == {"spin.path", "spin.read_order"}


@pytest.mark.parametrize(
    "pairs",
    [
        [(16.1, 14.1), (12, 12)],  # Weighing after an exact-boundary acceptance.
        [(20, 17)],  # Cannot finish after one out-of-balance pair.
        [(20, 17), (20, 17), (20, 17), (20, 20)],
    ],
)
async def test_report_and_records_agree_on_disallowed_balance_sequence(harvest, monkeypatch, pairs):
    data, _ = await harvest([(20, 20)])
    weighings = [dict(sample_plate_g=a, counterweight_g=b) for a, b in pairs]
    forms = deepcopy(weighings)
    forms[0]["barcode"] = "sample-17"
    data["result"]["weighings"] = weighings
    doc, _ = report(monkeypatch, data, forms)
    assert failures(doc) == {"balance"}


def test_historical_runtime_partition():
    capture = json.loads(HISTORICAL.read_bytes())
    rows = capture["timeline"]
    dt = datetime.fromisoformat
    elapsed = (dt(capture["end_time"]) - dt(capture["start_time"])).total_seconds()
    spans = []
    starts = {}
    totals = defaultdict(float)
    for row in rows:
        kind = row["kind"]
        if kind == "instrument.operation.started":
            assert row["operation"] not in starts
            starts[row["operation"]] = dt(row["timestamp"])
        elif kind == "instrument.operation.completed":
            start = starts.pop(row["operation"])
            end = dt(row["timestamp"])
            totals[row["operation"]] += (end - start).total_seconds()
            spans.append((start, end))
    assert not starts
    assert totals["configure and spin to standstill"] == pytest.approx(265.503301)
    assert totals["timed shake"] == pytest.approx(123.342, abs=0.001)
    assert sum(totals.values()) == pytest.approx(478.446457)
    operation_starts = sorted(s for s, _ in spans)
    prompts = {r["log_id"]: r for r in rows if r["kind"] == "operator_prompt_logged"}
    segments = []
    for answer in (r for r in rows if r["kind"] == "operator_answer_accepted"):
        prompt = prompts.pop(answer["form_id"].rsplit("/", 1)[1])
        logged = dt(prompt["logged_at"])
        following = next(t for t in operation_starts if t > logged)
        times = [logged, dt(prompt["observed_at"]), dt(answer["submitted_at"]), dt(answer["observed_at"]), following]
        segments.append([(b - a).total_seconds() for a, b in pairwise(times)])
        spans.append((logged, following))
    assert not prompts and len(segments) == 8
    ordered = sorted(spans)
    assert all(a[1] <= b[0] for a, b in pairwise(ordered))
    buckets = list(map(sum, zip(*segments, strict=True)))
    assert buckets == pytest.approx([43.503146, 152.943908, 35.911647, 41.598682])
    assert elapsed == pytest.approx(755.599)
    assert elapsed - sum(totals.values()) - sum(buckets) == pytest.approx(3.195160)


async def test_unsubstantiated_maintenance_path_is_unverified(harvest, monkeypatch):
    data, forms = await harvest([(20, 20)], recovery=True)
    receipt = next(r for r in data["records"] if r["kind"] == SPIN)
    # A returned acknowledgement after the retry cannot authorize that retry.
    after_standstill = datetime.fromisoformat(receipt["timestamp"]) + timedelta(seconds=1)
    receipt["payload"]["acknowledgement"]["at"] = after_standstill.isoformat()
    doc, export = report(monkeypatch, data, forms)
    assert all(r["kind"] != SPIN for r in export["timeline"])
    assert doc["scientific_verdict"] == "unverified"
    assert "spin" not in doc["recomputed"]
    assert doc["recomputed"]["mean"] == pytest.approx(0.0475)
