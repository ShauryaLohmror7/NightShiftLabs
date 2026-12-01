"""One bounded source-lowering attempt after a completed model proposal fails the graph contract."""

from nightshift.contracts import ErrorEnvelope, ValidationIssue
from nightshift.planning import PlanningError, build_plan

from ._verification import READ


def graph_rejection(composition):
    error = composition.error
    if (
        composition.status != "blocked"
        or composition.stage != "planning"
        or error.code != "planning.graph"
        or not composition.requests
        or composition.requests[-1].stage != "planning"
        or composition.requests[-1].response_status != "completed"
    ):
        return None
    # The orchestration loop spends an attempt on this rejection. It alone admits a second PLAN.
    receipt = composition.requests[-1]
    issue = ValidationIssue(
        rule_id="planning.graph",
        severity="error",
        expected="valid v1 action graph",
        actual="A04 rejected the model proposal",
        source_ref=receipt.response_id or "model_requests/planning",
        remediation="Review an independent A04 lowering of the complete original request.",
    )
    return error.model_copy(update={"issues": (issue,)})


def independent_reader_plan(spec, capabilities):
    # A03 preserves whole clauses. Reject uncited source content before allowing the narrower
    # reader verification path to reconstruct a candidate without the rejected model's actions.
    cursor = 0
    for span in sorted((r.source for r in spec.requirements), key=lambda s: s.start):
        if spec.protocol_text[cursor : span.start].strip():
            break
        cursor = max(cursor, span.end)
    if spec.ambiguities or spec.protocol_text[cursor:].strip():
        return ErrorEnvelope(code="repair.source", message="Review unresolved or uncovered protocol text.")
    try:
        plan = build_plan(spec, capabilities)
    except PlanningError as exc:
        # Failure of the independent lowering is terminal. Remediation requires owner review.
        return ErrorEnvelope(code=exc.envelope.code, message=exc.envelope.message)
    operations = [a.operation for a in plan.actions]
    if (
        operations.count(READ) != 1
        or operations.count("plate_mean") != 1
        or set(operations) - {READ, "plate_mean", "carrier_controller.retract", "carrier_controller.extend"}
        or "mean" not in spec.output_keys
        or set(spec.output_keys) - {"mean", "readings", "wavelength_nm"}
        or any(a.when or a.repeat_until or a.window for a in plan.actions)
    ):
        return ErrorEnvelope(
            code="repair.unsupported",
            message="Independent graph recovery requires a source-grounded single reader mean.",
        )
    return plan
