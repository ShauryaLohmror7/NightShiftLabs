"""Composition root. No platform controller or device clients are installed in this runtime."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from time import monotonic
from typing import Protocol
from uuid import uuid4

from nightshift.capabilities import catalog
from nightshift.contracts import ErrorEnvelope, LabState
from nightshift.guardian import validate
from nightshift.intake import extract_spec
from nightshift.orchestration import Checkpoint, Limits, Services, current_budget, orchestrate
from nightshift.planning import PlanningError, build_plan

from . import _gates
from ._bench import Bench
from ._proposal import graph_rejection, independent_reader_plan


DEFAULT_LIMITS = Limits()


class Archive(Protocol):
    def checkpoint(self, snapshot: Checkpoint): ...
    def record(self, run_id: str, kind: str, payload: dict, *, source: str): ...


@dataclass(frozen=True)
class RunResult:
    checkpoint: Checkpoint
    protocol_path: Path
    state_path: Path
    requested_output_dir: Path
    compiled_dir: Path | None
    archive_root: Path
    timing_review: dict | None

    def summary(self):
        s = self.checkpoint
        return {
            "stage": s.stage,
            "blocked_at": s.blocked_at,
            "owner": s.owner,
            "error": s.error.model_dump(mode="json") if s.error else None,
            "run_id": s.run_id,
            "source": s.mode,
            "plan_versions": [p.plan_version for p in s.versions],
            "plan_attempts": s.plan_attempts,
            "repairs": s.repairs,
            "tokens_used": s.tokens_used,
            "rejections": [r.model_dump(mode="json") for r in s.rejections],
            "protocol_path": str(self.protocol_path),
            "state_path": str(self.state_path),
            "requested_output_dir": str(self.requested_output_dir),
            "output_slug": self.requested_output_dir.name,
            "compiled_dir": str(self.compiled_dir) if self.compiled_dir else None,
            "compiler_binding": "local_reader_mock" if self.compiled_dir else None,
            "archive_root": str(self.archive_root),
            "timing_review": self.timing_review,
            "execution_run_id": s.receipt,
            "report": s.report.model_dump(mode="json") if s.report else None,
        }


def run_protocol(
    protocol_path: Path,
    *,
    state_path: Path,
    output_dir: Path,
    archive_root: Path,
    device_set: str,
    experiment_id: str | None = None,
    model: str | None = None,
    create_response: Callable | None = None,
    use_openai: bool = False,
    limits: Limits = DEFAULT_LIMITS,
    archive: Archive | None = None,
) -> RunResult:
    """Run synchronously on the supplied local fixture. Each call creates a new preparation run.

    Without a model, A03/A04 use their deterministic facades. An injected Responses callable or
    explicit use_openai opt-in selects A05's model composition. No device set is inferred.
    """
    protocol_path, state_path, archive_root = (Path(p).resolve() for p in (protocol_path, state_path, archive_root))
    # Preserve the final component so the compiler can reject a symlink destination.
    output_dir = Path(output_dir).absolute()
    run_id = str(uuid4())
    experiment_id = experiment_id or run_id
    snapshot = Checkpoint(run_id=run_id, experiment_id=experiment_id, mode="local_mock")
    compiled_dir = None
    timing_review = None

    def result():
        return RunResult(snapshot, protocol_path, state_path, output_dir, compiled_dir, archive_root, timing_review)

    def blocked(code, message, owner="runner"):
        nonlocal snapshot
        snapshot = snapshot.model_copy(
            update={
                "stage": "BLOCKED",
                "blocked_at": "SETUP",
                "owner": owner,
                "error": ErrorEnvelope(code=code, message=message),
            }
        )
        if archive is not None:
            archive.checkpoint(snapshot)
        return result()

    def record(kind, payload, *, source="development"):
        archive.record(run_id, kind, payload, source=source)

    try:
        if archive is None:
            from nightshift.evidence import ArtifactArchive

            archive = ArtifactArchive(archive_root)
        from nightshift.storage import SQLiteStore

        for name in ("local_execution", "resilience", "scheduling", "recovery"):
            import_module("nightshift." + name)
        if model is not None:
            from nightshift.model_api import Budget, compose_protocol
    except ImportError as exc:
        return blocked("dependency.missing", f"Install the integrated dependency {exc.name}.")
    try:
        text = protocol_path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return blocked("input.protocol", f"Supply a readable UTF-8 protocol at {protocol_path}.")
    try:
        state = LabState.model_validate_json(state_path.read_bytes())
    except (OSError, ValueError):
        return blocked("input.state", f"Supply a readable v1 LabState JSON file at {state_path}.")
    try:
        capabilities = catalog(device_set)
    except ValueError:
        return blocked("input.device_set", "Supply a device set supported by the event catalog.")
    if state.source != "local_mock":
        return blocked("state.source", "Supply a LabState explicitly attributed to local_mock.")
    if model is None and (use_openai or create_response is not None):
        return blocked("model.required", "Supply the model name for the requested Responses transport.")
    if use_openai and create_response is not None:
        return blocked("model.transport", "Select one Responses transport.")
    if not text.strip():
        return blocked("input.empty", "Protocol text is empty.")
    record(
        "inputs",
        {
            "experiment_id": experiment_id,
            "protocol_text": text,
            "protocol_path": str(protocol_path),
            "state_path": str(state_path),
            "requested_output_dir": str(output_dir),
            "device_set": device_set,
        },
        source="protocol",
    )
    record("initial_state", state.model_dump(mode="json"), source="local_mock")
    started = monotonic()
    composition = None
    recovered_version = None
    approved_validations = {}

    def extract(key, protocol):
        nonlocal composition
        if model is None:
            return extract_spec(key, protocol)
        allowance = current_budget()
        budget = Budget(
            wall_seconds=allowance.timeout_s,
            max_tokens=allowance.tokens_remaining if allowance.tokens_remaining is not None else Budget().max_tokens,
        )
        composition = compose_protocol(
            key,
            protocol,
            device_set=device_set,
            model=model,
            use_openai=use_openai,
            create_response=create_response,
            budget=budget,
        )
        record(
            "model_requests",
            {
                "model": model,
                "transport": composition.transport,
                "status": composition.status,
                "stage": composition.stage,
                "protocol_sha256": composition.protocol_sha256,
                "catalog_sha256": composition.catalog_sha256,
                "grounding_corrections": [
                    c.model_dump(mode="json") for c in getattr(composition, "grounding_corrections", ())
                ],
                "error_code": composition.error.code if composition.error else None,
                "requests": [r.model_dump(mode="json") for r in composition.requests],
            },
            source="openai" if composition.transport == "openai_responses" else "development",
        )
        if composition.stage == "planning" and composition.error is not None:
            record(
                "model_proposal_rejection",
                {
                    "error": composition.error.model_dump(mode="json"),
                    "response_id": composition.requests[-1].response_id
                    if composition.requests and composition.requests[-1].stage == "planning"
                    else None,
                },
            )
        return composition.spec or composition.error

    def planner(spec, capabilities, *, previous=None, issues=()):
        nonlocal recovered_version
        origin = "a04_guardian_repair" if previous else "a04_source"
        response_id = None
        if composition is not None and previous is None:
            response_id = composition.requests[-1].response_id if composition.requests else None
            if composition.status != "candidate":
                recoverable = graph_rejection(composition)
                rejected = recoverable or composition.error
                if not issues:
                    if rejected.code == "planning.ambiguity":
                        return rejected.model_copy(update={"code": "ambiguity"})
                    return rejected
                if recoverable is None or issues != recoverable.issues:
                    return rejected
                plan = independent_reader_plan(spec, capabilities)
                if isinstance(plan, ErrorEnvelope):
                    return plan
                recovered_version = plan.plan_version
                origin = "a04_source_after_graph_rejection"
            else:
                plan = composition.plan
                origin = "a05_event_planner"
        else:
            try:
                plan = build_plan(spec, capabilities, previous=previous, issues=issues)
            except PlanningError as exc:
                return exc.envelope
        record("plan_origin", {"plan_version": plan.plan_version, "origin": origin, "response_id": response_id})
        return plan

    def guardian(spec, plan, caps, state, *, schedule=None):
        verdict = validate(spec, plan, caps, state, schedule=schedule)
        record("validation", {"scheduled": schedule is not None, **verdict.model_dump(mode="json")})
        if verdict.status == "passed":
            approved_validations[plan.plan_version] = verdict
        return verdict

    def compile_plan(spec, plan, verdict, directory, *, schedule):
        nonlocal compiled_dir
        artifact = _gates.compile_local(spec, plan, verdict, directory, schedule=schedule)
        if not isinstance(artifact, ErrorEnvelope):
            compiled_dir = artifact.directory
            _gates.archive_package(artifact, record)
        return artifact

    def usage():
        if composition is None:
            return 0
        # A05 blocks if the provider omits accounting, and retains null fields in its receipts.
        if any(r.input_tokens is None or r.output_tokens is None for r in composition.requests):
            return None
        return sum(r.input_tokens + r.output_tokens for r in composition.requests)

    with closing(SQLiteStore(":memory:")) as store:
        bench = Bench(store, state, device_set, capabilities, record)

        def checkpoint(s):
            archive.checkpoint(s)
            bench.checkpoint(s)

        services = Services(
            extract_spec=extract,
            build_plan=planner,
            validate=guardian,
            local_mock=bench.mock,
            chaos=lambda spec, plan, caps, state: _gates.stress(
                plan, caps, state, approved_validations[plan.plan_version], record
            ),
            schedule=lambda plan, state: _gates.scheduled(plan, state, record),
            compile_plan=compile_plan,
            check=_gates.check_package,
            local_executor=bench,
            verify=bench.verify,
        )
        snapshot = orchestrate(
            experiment_id,
            text,
            run_id=run_id,
            services=services,
            capabilities=capabilities,
            state=state,
            output_dir=output_dir,
            limits=limits,
            checkpoint=checkpoint,
            tokens_used=usage if model is not None or limits.max_tokens is not None else None,
        )
    if composition is not None and snapshot.tokens_used != usage():
        snapshot = snapshot.model_copy(update={"tokens_used": usage()})
        archive.checkpoint(snapshot)
    # A10 can refuse an anchored plan before scheduling because its local executor has no
    # execution clock. Preserve that refusal and separately test the candidate's hard windows.
    if (
        snapshot.blocked_at == "LOCAL_MOCK"
        and snapshot.versions
        and monotonic() - started < limits.max_seconds
        and any(a.window for a in snapshot.versions[-1].actions)
    ):
        plan = snapshot.versions[-1]
        candidate = _gates.scheduled(plan, state, record)
        if isinstance(candidate, ErrorEnvelope):
            timing_review = {
                "plan_version": plan.plan_version,
                "status": "infeasible_or_unknown",
                "error": candidate.model_dump(mode="json"),
            }
        else:
            checked = validate(snapshot.spec, plan, capabilities, state, schedule=candidate)
            timing_review = {
                "plan_version": plan.plan_version,
                "status": checked.status,
                "validation": checked.model_dump(mode="json"),
            }
        record("timing_review", timing_review, source="estimate")
    record(
        "metrics",
        {
            "elapsed_s": monotonic() - started,
            "plan_attempts": snapshot.plan_attempts,
            "repairs": snapshot.repairs,
            "execution_status": snapshot.execution_status,
            "model_requests": len(composition.requests) if composition else 0,
            "independently_lowered_version": recovered_version,
            "tokens_used": snapshot.tokens_used,
            "source": "local_mock",
        },
    )
    return result()
