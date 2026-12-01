"""Integration with A03, A04, A05, A07, A09, A14 and the normal decorated SDK entrypoint."""

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from prefect.client.orchestration import get_client
from prefect.flows import load_flow_from_entrypoint
from shared import devices
from shared.steps import reader
from shared.steps.reader import _helpers

from nightshift.capabilities import catalog
from nightshift.compiler import CompiledWorkflow, compile_plan
from nightshift.compiler.local_reader import LocalReader, bind_local_reader
from nightshift.contracts import Interval, LabState, Schedule
from nightshift.guardian import validate
from nightshift.intake import extract_spec

from ._prefect_api import local_prefect_api

WELLS = ["B3", "F7", "H11"]
PARAMETERS = dict(
    wells=WELLS, wavelength=492, reference_wavelength=0, bandwidth=10, flashes=10, settle_time=0, plate_layout="96"
)


async def observed_schedule(entry, artifact, plan, parent_id):
    """Use completed Prefect phase intervals from this isolated run."""
    async with get_client() as api:
        recorded = {}
        for run in await api.read_flow_runs():
            if run.parent_task_run_id and (await api.read_task_run(run.parent_task_run_id)).flow_run_id == parent_id:
                assert run.state.is_completed()
                phase = await api.read_flow(run.flow_id)
                recorded[phase.name] = (run.start_time, run.end_time)
    assert len(recorded) == len(plan.actions)
    origin = min(start for start, _ in recorded.values())
    intervals = []
    for action in plan.actions:
        location = artifact.action_map[action.action_id]
        phase = getattr(entry, location.function)
        start, end = recorded[phase.name]
        intervals.append(
            Interval(
                action_id=action.action_id,
                resources=action.resources,
                start_s=(start - origin).total_seconds(),
                end_s=(end - origin).total_seconds(),
            )
        )
    return Schedule(plan_version=plan.plan_version, basis="observed", baseline=(), intervals=tuple(intervals))


@pytest.mark.parametrize("scenario", ["prose", "carrier-repair", "changed-at-dispatch"])
async def test_reader_mean_pipeline(tmp_path, monkeypatch, scenario):
    build_plan = pytest.importorskip("nightshift.planning", reason="requires A04 integration").build_plan
    repair = scenario == "carrier-repair"
    text = (
        "Run reader.measurement_controller.read_absorbance with " + json.dumps(PARAMETERS)
        if repair
        else "Read B3, F7, H11 at 492 nm"
    )
    spec = extract_spec("optics-practice", text + ". Compute the mean absorbance. RESULT keys: readings, mean.")
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    caps = catalog("sim-4")
    plan = build_plan(spec, caps)
    observations = []
    carrier = "extended"

    def snapshot():
        observations.append(carrier)
        return LabState(
            timestamp=datetime.now(UTC),
            source="local_mock",
            connection="connected",
            plate_locations={"test-plate": "READER"},
            resource_states={"reader.carrier": carrier},
            evidence_ids=(f"mock-observation-{len(observations)}",),
        )

    state = snapshot()
    verdict = validate(spec, plan, caps, state)
    if repair:
        assert verdict.status == "failed"
        problems = [i for i in verdict.issues if i.severity != "warning"]
        assert [(i.rule_id, i.actual, i.expected) for i in problems] == [
            ("state.interlock", {"reader.carrier": "extended"}, {"reader.carrier": ["retracted"]})
        ]
        parent = plan
        plan = build_plan(spec, caps, previous=parent, issues=verdict.issues)
        assert plan.parent_version == parent.plan_version
        retract, read, mean = plan.actions
        assert set(plan.changed_action_ids) == {read.action_id, retract.action_id}
        assert plan.evidence_ids == state.evidence_ids
        assert read.parameters == parent.actions[0].parameters == PARAMETERS
        assert mean == parent.actions[-1]
        verdict = validate(spec, plan, caps, state)
    assert verdict.status == "passed", verdict
    retract, read, mean = plan.actions
    assert retract.operation == "carrier_controller.retract"
    assert read.operation == "measurement_controller.read_absorbance" and read.parameters == PARAMETERS
    assert mean.operation == "plate_mean" and mean.parameters == {"read_action_id": read.action_id}
    if not repair:
        (wavelength,) = [r for r in spec.requirements if r.quantity]
        assert wavelength.source.quote == "492 nm"
        assert read.expected_effects["quantity_bindings"][wavelength.requirement_id] == "wavelength"

    candidate = None
    if importlib.util.find_spec("nightshift.scheduling") is not None:
        from nightshift.scheduling import schedule

        # These fixture durations supply an explicit prediction for the virtual bench.
        # The completed Prefect intervals collected below remain independent measurements.
        estimates = {retract.action_id: 2, read.action_id: 5}
        prediction_state = state.model_copy(
            update={"resource_states": {**state.resource_states, "duration_estimates_s": estimates}}
        )
        candidate = schedule(plan, prediction_state)
        assert isinstance(candidate, Schedule), candidate
        verdict = validate(spec, plan, caps, state, schedule=candidate)
        assert verdict.status == "passed", verdict

    slug = "practice-" + scenario
    dest = tmp_path / slug
    artifact = compile_plan(spec, plan, verdict, dest, local_reader_mock=True, schedule=candidate)
    assert isinstance(artifact, CompiledWorkflow), artifact
    assert set(artifact.action_map) == {a.action_id for a in plan.actions}
    monkeypatch.chdir(tmp_path)
    # Prefect temporarily needs its entry file's directory and working directory.
    # Give the loader a test-scoped list, keeping the project's src off sys.path.
    monkeypatch.setattr(sys, "path", sys.path.copy())
    entry_file = dest / "src" / slug.replace("-", "_") / "workflow.py"
    loaded = load_flow_from_entrypoint(f"{entry_file}:compiled_flow", use_placeholder_flow=False)
    entry = sys.modules[loaded.fn.__module__]
    assert str(dest / "src") not in sys.path
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock()
    service = client.get_service.return_value
    monkeypatch.setattr(_helpers, "Client", lambda: client)
    monkeypatch.setitem(devices._cache, "devices", [("Infinite 200 Pro - Sim 4", ["fixture-reader"])])

    async def close_carrier():
        nonlocal carrier
        if scenario != "changed-at-dispatch":
            carrier = "retracted"

    service.carrier_controller.retract.side_effect = close_carrier
    service.measurement_controller.read_absorbance.return_value = {
        "Wavelength": 492,
        "Bandwidth": 10,
        "WellIds": WELLS[::-1],
        "Absorbances": [0.07, 0.02, 0.03],
    }
    logger = MagicMock()
    monkeypatch.setattr(entry, "get_logger", lambda: logger)
    fixture = LocalReader(snapshot, reader.extend_carrier, reader.retract_carrier, reader.read_absorbance)
    async with local_prefect_api(tmp_path, monkeypatch):
        with bind_local_reader(fixture):
            if scenario == "changed-at-dispatch":
                with pytest.raises(RuntimeError, match=r"state\.interlock"):
                    await entry.compiled_flow()
                service.measurement_controller.read_absorbance.assert_not_awaited()
                assert observations == ["extended", "extended", "extended"]
                assert not any(c.args[0].startswith("RESULT ") for c in logger.info.call_args_list)
                return
            final_state = await entry.compiled_flow(return_state=True)
            assert final_state.is_completed()
            actual = await final_state.result()
        observed = await observed_schedule(entry, artifact, plan, final_state.state_details.flow_run_id)
        revalidated = validate(spec, plan, caps, state, schedule=observed)
        assert revalidated.status == "passed", revalidated.model_dump_json()
    expected = {"readings": {"B3": 0.03, "F7": 0.02, "H11": 0.07}, "mean": 0.04}
    assert actual == expected
    assert observations == ["extended", "extended", "retracted"]
    assert client.get_service.await_count == 2
    service.measurement_controller.read_absorbance.assert_awaited_once_with(**PARAMETERS)
    messages = [c.args[0] for c in logger.info.call_args_list if c.args[0].startswith("RESULT ")]
    assert [json.loads(m[7:]) for m in messages] == [expected]


def test_extracted_reader_bundle(tmp_path, monkeypatch):
    from nightshift.planning import build_plan

    source = "Read C4, E9, G12 at 492 nm. Calculate the mean optical density. RESULT keys: wavelength_nm, mean."
    spec = extract_spec("reader-spot-check", source)
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    caps = catalog("sim-4")
    plan = build_plan(spec, caps)
    state = LabState(
        timestamp=datetime.now(UTC),
        source="local_mock",
        connection="connected",
        plate_locations={"spot-check": "READER"},
        resource_states={"reader.carrier": "extended"},
        evidence_ids=("mock-reader-inventory",),
    )
    verdict = validate(spec, plan, caps, state)
    assert verdict.status == "passed", verdict
    assert {i.rule_id for i in verdict.issues} == {"guard.recheck"}
    dest = tmp_path / "spot-reading"
    artifact = compile_plan(spec, plan, verdict, dest, local_reader_mock=True)
    assert isinstance(artifact, CompiledWorkflow), artifact
    assert plan.actions[1].parameters["wells"] == ["C4", "E9", "G12"]
    result = subprocess.run(
        [sys.executable, "-m", "nightshift.compiler.check_bundle", str(dest)],
        cwd=Path(__file__).resolve().parents[2],
        env={"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("PASS spot-reading/src/spot_reading/workflow.py:compiled_flow")
    assert "[local reader fixture required for execution]" in result.stdout
