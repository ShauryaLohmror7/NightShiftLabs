"""Optional bindings on the canonical A15 host. No controller is constructed here."""
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from fastapi import Request
from jsonschema.exceptions import ValidationError as SchemaError

from nightshift.controller.queue import Conflict as QueueConflict, Controller
from nightshift.contracts import Model, Text
from nightshift.runner.handoff import OperatorApproval, PackageIdentity, PackageReview, PlatformHandoff
from nightshift.storage import Conflict, NotFound
from nightshift.platform.feed import snapshot_root
from nightshift.platform.levels import load_capture
from .errors import Problem, conflict, unavailable
from .models import RunSnapshot


class PlatformCapability(Model):
    experiment_id: Text
    plan_version: Text
    available: bool
    state: Literal["read_only", "authentication_required", "not_approved", "stale_version", "unavailable", "ready", "wrong_mode"]
    package: PackageIdentity | None


class PlatformRecording(Model):
    run_id: Text
    platform_run_id: Text | None
    level: int | None


class OperatorCapability(Model):
    run_id: Text
    available: bool
    state: Literal["ready", "read_only", "authentication_required", "not_authorized", "no_pending_form", "unavailable"]
    form_id: Text | None


def principal(request: Request) -> str:
    actor = getattr(request.state, "nightshift_caller", None)
    if getattr(request.state, "nightshift_controller", False) is not True or not isinstance(actor, str) or not actor.strip():
        raise Problem(403, "unauthorized", "An authenticated controller operator is required.")
    return actor


@contextmanager
def queue_errors():
    try:
        yield
    except PermissionError:
        raise Problem(403, "not_approved", "The controller has not authorized this operation.") from None
    except KeyError:
        raise Problem(404, "not_found", "The controller resource was not found.") from None
    except QueueConflict:
        raise conflict("The controller receipt or current form conflicts with this request.") from None
    except (ValueError, SchemaError):
        raise Problem(422, "invalid_payload", "The controller could not validate the request.") from None
    except (OSError, RuntimeError):
        raise unavailable("The controller transport") from None


def register_platform_review(store, review: PackageReview):
    """Host startup imports the host-owned reviewed version under its real A15 experiment ID."""
    review = PackageReview.model_validate_json(review.model_dump_json())
    identity, spec, plan = review.package, review.spec, review.plan
    if (identity.experiment_id != spec.experiment_id or identity.experiment_id != plan.experiment_id
            or identity.plan_version != plan.plan_version):
        raise ValueError("Package, protocol and plan identity differ")
    with store.transaction():
        try:
            old = store.get_experiment(spec.experiment_id)
        except NotFound:
            store.create_experiment(spec.experiment_id, spec.protocol_text, "platform")
            old = store.get_experiment(spec.experiment_id)
        if old["mode"] != "platform" or old["protocol_text"] != spec.protocol_text:
            raise Conflict("Experiment identity already belongs to different inputs")
        if old["spec"] is None:
            store.save_spec(spec)
        elif old["spec"] != spec.model_dump(mode="json"):
            raise Conflict("Experiment identity already belongs to another spec")
        prior = next((p for p in store.list_versions(spec.experiment_id) if p.plan_version == plan.plan_version), None)
        if prior is None:
            store.append_plan(plan)
        elif prior != plan:
            raise Conflict("Stored revision differs from reviewed revision")


@dataclass(frozen=True)
class ControllerHost:
    queue: Controller
    lookup_approval: Callable[[str, str, str], OperatorApproval | None]
    list_approved: Callable[[str], Iterable[tuple[str, str]]]
    authorize_run: Callable[[str, str, Literal["read", "respond"]], bool]

    assignment: tuple[str, str] = field(init=False)

    def __post_init__(self):
        if not isinstance(self.queue.approved, PlatformHandoff) or self.queue.platform.source != "platform":
            raise ValueError("Use the designated platform controller with its installed PlatformHandoff")
        object.__setattr__(self, "assignment", tuple(self.queue.platform.assignment))

    def approval(self, actor, experiment, version, store):
        if self.queue.platform.assignment != self.assignment:
            raise PermissionError("Controller assignment changed")
        approval = self.lookup_approval(actor, experiment, version)
        if not isinstance(approval, OperatorApproval) or (approval.package.experiment_id,
                approval.package.plan_version, approval.operator) != (experiment, version, actor):
            raise PermissionError("Approval absent or mismatched")
        # A browser experiment must contain exactly what the controller reviewed.
        # The handoff checks the A15 registry, actual package and current observations again.
        review = self.queue.approved.load_review(experiment, version)
        local = store.get_experiment(experiment)
        versions = store.list_versions(experiment)
        if (not isinstance(review, PackageReview) or review.package != approval.package or local["mode"] != "platform"
                or local["spec"] != review.spec.model_dump(mode="json") or review.plan not in versions):
            raise PermissionError("Controller package differs from the selected experiment")
        return approval

    def preflight(self, actor, experiment, version, store):
        approval = self.approval(actor, experiment, version, store)
        return self.queue.approved.preflight(self.queue, actor=actor, approval=approval)

    def offer(self, actor, experiment, version, store):
        approval = self.approval(actor, experiment, version, store)
        return RunSnapshot(**self.queue.approved.offer(self.queue, actor=actor, approval=approval))

    def allow_run(self, actor, run_id, operation):
        if self.queue.platform.assignment != self.assignment or self.authorize_run(actor, run_id, operation) is not True:
            raise PermissionError("Unauthorized run access")

    def snapshot(self, actor, context):
        run_id = context["run_id"]
        self.allow_run(actor, run_id, "read")
        result = RunSnapshot(**self.queue.get(run_id))
        if (result.run_id, result.plan_version, result.source) != (run_id, context["plan_version"], "platform"):
            raise PermissionError("Run identity disagrees with the controller")
        return result

    def recording(self, actor, context, root):
        run_id = context["run_id"]
        snapshot = self.snapshot(actor, context)
        rows = self.queue.events(run_id)
        receipts = [e for e in rows if e.kind in ("started", "attached")]
        result = {"run_id": run_id, "platform_run_id": None, "level": None}
        if not receipts:
            return result
        if len(receipts) != 1 or any((e.run_id, e.plan_version, e.source) !=
                                     (run_id, snapshot.plan_version, "platform") for e in rows):
            raise QueueConflict("Ambiguous run identity")
        remote = str(UUID(receipts[0].payload["platform_run_id"]))
        result["platform_run_id"] = remote
        queued = [e for e in rows if e.kind == "queued"]
        if len(queued) != 1:
            return result
        matches = []
        directory = snapshot_root(root) / "evidence" / "platform"
        for level in range(1, 9):
            try:
                capture = load_capture(directory / f"level-{level}" / (remote + ".json"), level)
            except (OSError, KeyError, TypeError, ValueError):
                continue
            if ((capture.get("team_name"), capture.get("device_set")) == self.assignment
                    and capture.get("controller_run_id", capture["run_id"]) == run_id
                    and capture["plan_version"] == snapshot.plan_version
                    and capture.get("experiment_id") == context["experiment_id"]
                    and capture.get("workflow_slug") == queued[0].payload.get("workflow")):
                matches.append(level)
        if len(matches) == 1:
            result["level"] = matches[0]
        return result
