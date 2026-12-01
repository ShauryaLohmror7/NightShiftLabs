"""Evidence checks for one terminal run. No device or network access."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from nightshift.contracts import ExecutionEvent, ExperimentResult, ExperimentSpec, Origin, WorkflowPlan
from shared.library.science import UndefinedReadAgreement, wash_result

Verdict = Literal["passed", "failed", "unverified"]


class IncompleteEvidence(ValueError):
    """The available events cannot identify a unique measured input."""


@dataclass(frozen=True)
class Observation:
    """Select one observation by reviewed action ID and observed event kind."""

    action_id: str
    kind: str

    def select(self, events: Sequence[ExecutionEvent]) -> ExecutionEvent:
        matches = [e for e in events if (e.action_id, e.kind) == (self.action_id, self.kind)]
        if len(matches) != 1:
            raise IncompleteEvidence(f"Expected one {self.kind} event for {self.action_id}; found {len(matches)}")
        return matches[0]


@dataclass(frozen=True)
class RequirementFinding:
    verdict: Verdict
    event_ids: tuple[str, ...]


def _equal(left: object, right: object) -> bool:
    """Compare JSON values structurally, preserving the distinction between false and zero."""
    if type(left) in (float, int) and type(right) in (float, int):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right, strict=True))
    return left == right


def observed_fields(
    observation: Observation, expected: Mapping,
) -> Callable[[Sequence[ExecutionEvent]], RequirementFinding]:
    """Build a requirement check on fields actually returned by a specific observed action."""
    if not expected:
        raise ValueError("A field check requires at least one expected value")

    def check(events: Sequence[ExecutionEvent]) -> RequirementFinding:
        event = observation.select(events)
        if any(k not in event.payload for k in expected):
            return RequirementFinding("unverified", (event.event_id,))
        matches = all(_equal(event.payload[k], v) for k, v in expected.items())
        return RequirementFinding("passed" if matches else "failed", (event.event_id,))

    return check


def wash_from_events(
    barcode: Observation, read: Observation, *, threshold: float, wavelength_nm: int,
) -> Callable[[Sequence[ExecutionEvent]], tuple[dict, Verdict]]:
    """Bind the wash recomputation to observed barcode and reader events selected by the caller."""
    def recompute(events: Sequence[ExecutionEvent]) -> tuple[dict, Verdict]:
        scanned, acquired = barcode.select(events), read.select(events)
        if scanned.sequence >= acquired.sequence:
            raise ValueError("The barcode must be acquired before reading the plate")
        if scanned.plate_id and acquired.plate_id and scanned.plate_id != acquired.plate_id:
            raise ValueError("The scanned plate and the measured plate differ")
        device = acquired.payload
        result = wash_result(scanned.payload["barcode"], device["readings"], threshold, device["wavelength_nm"])
        passed = result["passed"] and _equal(device["wavelength_nm"], wavelength_nm)
        return result, "passed" if passed else "failed"

    return recompute


def verify_result(
    spec: ExperimentSpec, plan: WorkflowPlan, *, run_id: str, source: Origin,
    run_status: Literal["completed", "stopped", "failed"], reported: dict, events: Sequence[ExecutionEvent],
    checks: Mapping[str, Callable[[Sequence[ExecutionEvent]], RequirementFinding]],
    recompute: Callable[[Sequence[ExecutionEvent]], tuple[dict, Verdict]] | None = None,
    output_variants: Sequence[Sequence[str]] | None = None,
) -> ExperimentResult:
    """Join checked observations to requirements, then compare the reported payload with an independent reduction.

    A requirement evaluator sees only events linked by its plan actions. The reducer sees the run's
    ordered action events. Both are trusted protocol-specific callables; unsupported checks remain
    unverified. Missing evidence is distinct from a measured failure or an incorrect result.
    For conditional result shapes, pass all source-declared key sets. The reducer determines
    the active branch from observations. The spec retains the union of keys across branches.
    """
    if spec.experiment_id != plan.experiment_id:
        raise ValueError("Spec and plan belong to different experiments")
    requirement_ids = {r.requirement_id for r in spec.requirements}
    actions = {a.action_id: a for a in plan.actions}
    if set(checks) - requirement_ids or any(set(a.requirement_ids) - requirement_ids for a in actions.values()):
        raise ValueError("Unknown requirement reference")

    seen_ids, seen_seq = set(), set()
    linked = {r.requirement_id: [] for r in spec.requirements}
    observed = []
    for event in sorted(events, key=lambda e: e.sequence):
        if (event.run_id, event.plan_version, event.source) != (run_id, plan.plan_version, source):
            raise ValueError("Evidence has a different run, plan version or source")
        if event.event_id in seen_ids or event.sequence in seen_seq:
            raise ValueError("Duplicate event ID or sequence")
        seen_ids.add(event.event_id)
        seen_seq.add(event.sequence)
        if event.action_id is None:
            continue
        if event.action_id not in actions:
            raise ValueError(f"Unknown action ID {event.action_id}")
        observed.append(event)
        for req_id in actions[event.action_id].requirement_ids:
            linked[req_id].append(event)

    evidence = {}
    verdicts = []
    for req_id, candidates in linked.items():
        finding = RequirementFinding("unverified", ())
        if req_id in checks and candidates:
            try:
                finding = checks[req_id](tuple(candidates))
            except (IncompleteEvidence, KeyError):
                pass
        if set(finding.event_ids).difference(e.event_id for e in candidates):
            raise ValueError(f"Unlinked evidence for requirement {req_id}")
        if finding.verdict not in ("passed", "failed", "unverified"):
            raise ValueError("Unknown requirement verdict")
        evidence[req_id] = finding.event_ids
        verdicts.append(finding.verdict if finding.event_ids else "unverified")

    shapes = [set(spec.output_keys)] if output_variants is None else [set(shape) for shape in output_variants]
    if not shapes or set().union(*shapes) != set(spec.output_keys):
        raise ValueError("Result shapes must cover exactly the output keys of the spec")
    if (reported or run_status == "completed") and set(reported) not in shapes:
        verdicts.append("failed")
    if recompute is None or not observed or not reported:
        verdicts.append("unverified")
    else:
        try:
            expected, scientific_verdict = recompute(tuple(observed))
        except (IncompleteEvidence, KeyError, UndefinedReadAgreement):
            verdicts.append("unverified")
        except (ValueError, ArithmeticError):
            verdicts.append("failed")
        else:
            if scientific_verdict not in ("passed", "failed", "unverified"):
                raise ValueError("Unknown scientific verdict")
            verdicts.append(scientific_verdict if _equal(expected, reported) else "failed")

    if spec.ambiguities or run_status != "completed":
        verdicts.append("unverified")
    verdict = "failed" if "failed" in verdicts else "unverified" if "unverified" in verdicts else "passed"
    return ExperimentResult(
        experiment_id=spec.experiment_id, run_id=run_id, plan_version=plan.plan_version, source=source,
        run_status=run_status, verification=verdict, result=reported, evidence_by_requirement=evidence,
    )
