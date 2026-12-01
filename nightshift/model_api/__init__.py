"""Opt-in server-side composition producing an unapproved event workflow candidate."""

from collections.abc import Callable
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from typing import Literal

from jsonschema import ValidationError as SchemaError
from pydantic import BaseModel, ValidationError

from nightshift.capabilities import catalog, validate_parameters
from nightshift.contracts import ErrorEnvelope, ExperimentSpec, WorkflowPlan
from nightshift.intake import event_extractor

from ._grounding import Grounding, GroundingCorrection
from ._requests import Blocked, Budget, Receipt, Requests

__all__ = ["Budget", "Composition", "compose_protocol"]


class Composition(BaseModel):
    status: Literal["blocked", "candidate"]
    stage: Literal["setup", "intake", "planning"]
    experiment_id: str
    model: str
    device_set: str
    mode: Literal["development", "timed_run"]
    transport: Literal["openai_responses", "injected"]
    protocol_sha256: str
    catalog_sha256: str | None = None
    spec: ExperimentSpec | None = None
    plan: WorkflowPlan | None = None
    error: ErrorEnvelope | None = None
    requests: tuple[Receipt, ...] = ()
    grounding_corrections: tuple[GroundingCorrection, ...] = ()


_NON_DEVICE = {
    "operator": {"operator.input", "operator.confirm"},
    "wait": {"wait"},
    "compute": {"science.wash_result", "result.project", "plate_mean"},
}


def _verify_candidate(plan, caps, device_set):
    allowed = {(cap.device_type, cap.operation) for cap in caps}
    for action in plan.actions:
        if action.kind == "device" and len(action.resources) == 1:
            device = action.resources[0]
            if (device, action.operation) in allowed:
                try:
                    validate_parameters(device_set, device, action.operation, action.parameters)
                except (SchemaError, ValueError, TypeError):
                    raise Blocked(
                        code="scope.parameters", message="Arguments violate the event device constraints."
                    ) from None
                continue
        if action.operation not in _NON_DEVICE.get(action.kind, ()):
            raise Blocked(
                code="scope.operation", message="Action is outside the reviewed event plate-workcell operations."
            )


DEFAULT_BUDGET = Budget()


def compose_protocol(
    experiment_id: str,
    protocol_text: str,
    *,
    device_set: str,
    model: str,
    use_openai: bool = False,
    create_response: Callable | None = None,
    budget: Budget = DEFAULT_BUDGET,
    mode: Literal["development", "timed_run"] = "development",
    timed_recorder: Callable | None = None,
) -> Composition:
    """Bind the real intake and planning facades. Pass the original protocol verbatim.

    A09/B02 can consume result.spec and result.plan when status is 'candidate'.
    Live calls require use_openai=True. Timed mode also requires a dedicated
    organizer UsageLog.record sink. Injected transports are development-only.
    """
    ledger = Requests(budget, timed_recorder)
    result = Composition(
        status="blocked",
        stage="setup",
        experiment_id=experiment_id,
        model=model,
        device_set=device_set,
        mode=mode,
        transport="injected" if create_response is not None else "openai_responses",
        protocol_sha256=sha256(protocol_text.encode("utf-8")).hexdigest(),
    )
    try:
        if not (model.strip() and protocol_text.strip() and experiment_id.strip()):
            raise Blocked(code="input.invalid", message="Supply a model, experiment ID and nonempty UTF-8 protocol.")
        if create_response is None and use_openai is not True:
            raise Blocked(code="model.disabled", message="Live Responses access requires explicit opt-in.")
        if (mode == "timed_run") != (timed_recorder is not None) or (
            mode == "timed_run" and create_response is not None
        ):
            raise Blocked(
                code="usage.mode", message="Timed runs require a live client and a dedicated timed-run usage recorder."
            )
        try:
            from nightshift.planning import PlanningError, event_planner
        except ImportError:
            raise Blocked(
                code="dependency.planner", message="Install the A04 planning facade in this checkout."
            ) from None
        try:
            caps = tuple(c for c in catalog(device_set) if "not" not in c.parameters_schema)
        except ValueError:
            raise Blocked(code="scope.device_set", message="Provide a valid assigned device set.") from None
        material = json.dumps([c.model_dump(mode="json") for c in caps], sort_keys=True, separators=(",", ":"))
        result.catalog_sha256 = sha256(material.encode()).hexdigest()

        with ExitStack() as stack:
            result.stage = "intake"
            ledger.check_stage()
            if create_response is None:
                try:
                    from openai import OpenAI

                    client = stack.enter_context(
                        OpenAI(
                            api_key=os.environ["OPENAI_API_KEY"],
                            base_url="https://api.openai.com/v1",
                            timeout=budget.request_timeout,
                            max_retries=0,
                        )
                    )
                except Exception:  # noqa: BLE001 - external client/recorder errors can contain private data.
                    raise Blocked(
                        code="model.client", message="Check the server-side OpenAI package and key configuration."
                    ) from None
                create_response = client.responses.create
            grounding = Grounding.from_protocol(experiment_id, protocol_text, caps)
            extract = event_extractor(
                create_response=ledger.transport("intake", create_response, grounding),
                record_usage=ledger.record,
                model=model,
            )
            spec = extract(experiment_id, protocol_text)
            if spec.protocol_text != protocol_text or spec.experiment_id != experiment_id:
                raise Blocked(code="source.changed", message="Intake changed the immutable protocol or experiment ID.")
            spec, result.grounding_corrections = grounding.reconcile(spec)
            result.spec = spec
            if spec.ambiguities:
                raise Blocked(
                    code="intake.ambiguity", message="Resolve the questions in spec.ambiguities before planning."
                )

            result.stage = "planning"
            ledger.check_stage()
            plan = event_planner(
                create_response=ledger.transport("planning", create_response, grounding),
                record_usage=ledger.record,
                model=model,
            )(spec, caps)
            _verify_candidate(plan, caps, device_set)
            grounding.check_plan(spec, plan)
            ledger.remaining_time()
        result.plan = plan
        result.status = "candidate"
    except Blocked as exc:
        result.error = exc.error
    except Exception as exc:  # noqa: BLE001 - prevent provider diagnostics from escaping.
        # PlanningError.actual can contain raw model text or a complete schema.
        # Return the planner's rule and static remediation, never exception reprs.
        if result.stage == "planning" and isinstance(exc, PlanningError):
            if exc.envelope.code == "planning.ambiguity":
                # A04 has validated this field as the planner's clarification questions.
                result.error = exc.envelope
            else:
                result.error = ErrorEnvelope(code=exc.envelope.code, message=exc.envelope.message)
        elif isinstance(exc, ValidationError):
            result.error = ErrorEnvelope(code="artifact.invalid", message="Artifact failed v1 schema validation.")
        else:
            result.error = ErrorEnvelope(code="model.failed", message="Composition failed in the indicated stage.")
    result.requests = tuple(ledger.receipts)
    return result
