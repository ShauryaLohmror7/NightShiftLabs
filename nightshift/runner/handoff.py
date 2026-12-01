"""Controller-host binding for offers to A15's existing queue."""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from nightshift.capabilities import catalog
from nightshift.contracts import (
    DeviceSet,
    ExperimentSpec,
    LabState,
    Model,
    Schedule,
    Text,
    ValidationResult,
    WorkflowPlan,
)
from nightshift.controller import platform
from nightshift.controller.queue import Controller
from nightshift.guardian import validate


class PackageIdentity(Model):
    team: Text
    device_set: DeviceSet
    experiment_id: Text
    plan_version: Text
    slug: Annotated[str, Field(pattern=r"^w\d+-[a-z0-9]+(?:-[a-z0-9]+)*$")]
    revision: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class OperatorApproval(Model):
    approval_id: Text
    operator: Text
    package: PackageIdentity


class PackageReview(Model):
    """Retrieved by the host from its independent, immutable platform package review."""

    package: PackageIdentity
    binding: Literal["platform"]
    spec: ExperimentSpec
    plan: WorkflowPlan
    schedule: Schedule
    package_check: ValidationResult
    bound_guards: tuple[tuple[Text, Text], ...]


class PlatformObservation(Model):
    team: Text
    device_set: DeviceSet
    state: LabState


class PlatformHandoff:
    """Install as the existing A15 Controller's approved resolver at host startup.

    All four callbacks belong to the authenticated controller host. Only OperatorApproval
    is operator input. The original A15 registry stays authoritative for every lookup.
    """

    def __init__(
        self,
        *,
        approved: Callable[[str, str], tuple[str, str]],
        load_review: Callable[[str, str], PackageReview],
        observe: Callable[[str, str], PlatformObservation],
        authorize: Callable[[str, OperatorApproval], bool],
    ):
        self.approved = approved
        self.load_review = load_review
        self.observe = observe
        self.authorize = authorize
        self._expected = ContextVar[PackageIdentity | None]("a15_offer", default=None)

    def __call__(self, experiment_id, version):
        # A15 does this lookup again inside the enqueue transaction. A changed registry
        # entry must abort there, before the job exists. Other requests keep A15's own policy.
        actual = self.approved(experiment_id, version)
        expected = self._expected.get()
        if expected is not None and (
            (experiment_id, version) != (expected.experiment_id, expected.plan_version)
            or tuple(actual) != (expected.slug, expected.revision)
        ):
            message = "A15 registry does not match the operator-approved package."
            raise PermissionError(message)
        return actual

    @contextmanager
    def _checked_offer(self, queue: Controller, actor: str, approval: OperatorApproval):
        if not isinstance(approval, OperatorApproval):
            message = "An explicit operator approval is required."
            raise PermissionError(message)
        approval = OperatorApproval.model_validate_json(approval.model_dump_json())
        identity = approval.package
        scope = (identity.team, identity.device_set)
        if (
            queue.approved is not self
            or queue.platform.source != "platform"
            or queue.platform.assignment != scope
            or actor != approval.operator
            or self.authorize(actor, approval) is not True
        ):
            message = "The controller scope, authenticated operator or exact approval does not match."
            raise PermissionError(message)
        token = self._expected.set(identity)
        try:
            self(identity.experiment_id, identity.plan_version)
            self._verify_package(identity)
            yield identity
        finally:
            self._expected.reset(token)

    def preflight(self, queue: Controller, *, actor: str, approval: OperatorApproval) -> PackageIdentity:
        """Review the actual scoped package and observation without creating a queue job."""
        with self._checked_offer(queue, actor, approval) as identity:
            return identity

    def offer(self, queue: Controller, *, actor: str, approval: OperatorApproval) -> dict:
        with self._checked_offer(queue, actor, approval) as identity:
            receipt = queue.enqueue(
                actor, identity.experiment_id, identity.plan_version, "offer:" + approval.approval_id
            )
        # Replayed idempotency receipts take A15's early-return path. Match their durable
        # queued event to the approved digest before exposing them as this offer's receipt.
        if (receipt["source"], receipt["plan_version"]) != ("platform", identity.plan_version) or not any(
            e.kind == "queued"
            and e.run_id == receipt["run_id"]
            and e.source == "platform"
            and e.plan_version == identity.plan_version
            and e.payload.get("workflow") == identity.slug
            and e.payload.get("revision") == identity.revision
            for e in queue.events(receipt["run_id"])
        ):
            message = "Reconcile the A15 receipt against the approved package before any retry."
            raise ValueError(message)
        return receipt

    def _verify_package(self, identity):
        review = self.load_review(identity.experiment_id, identity.plan_version)
        try:
            if isinstance(review, PackageReview):
                review = PackageReview.model_validate_json(review.model_dump_json())
        except ValidationError:
            message = "Platform package review failed contract validation."
            raise PermissionError(message) from None
        if (
            not isinstance(review, PackageReview)
            or review.binding != "platform"
            or review.package != identity
            or review.spec.experiment_id != identity.experiment_id
            or review.plan.experiment_id != identity.experiment_id
            or review.plan.plan_version != identity.plan_version
            or review.schedule.plan_version != identity.plan_version
            or review.package_check.plan_version != identity.plan_version
            or review.package_check.status != "passed"
        ):
            message = "An independent platform package check for this exact review is required."
            raise PermissionError(message)
        if platform.reviewed_revision(platform.ROOT, identity.slug) != identity.revision:
            message = "Current controller checkout differs from the reviewed package digest."
            raise PermissionError(message)
        if (platform.ROOT / identity.slug / "src" / identity.slug.replace("-", "_") / "_mock_plan.py").exists():
            message = "The A06 package contains a local reader binding."
            raise PermissionError(message)
        observation = self.observe(identity.team, identity.device_set)
        if (
            not isinstance(observation, PlatformObservation)
            or (observation.team, observation.device_set) != (identity.team, identity.device_set)
            or observation.state.source != "platform"
            or observation.state.connection != "connected"
            or not observation.state.evidence_ids
        ):
            message = "A connected platform observation for the assigned team and device set is required."
            raise PermissionError(message)
        verdict = validate(
            review.spec, review.plan, catalog(identity.device_set), observation.state, schedule=review.schedule
        )
        if verdict.status != "passed" or verdict.plan_version != identity.plan_version:
            rules = ", ".join(sorted({i.rule_id for i in verdict.issues if i.severity != "warning"}))
            message = f"Platform schedule revalidation blocked the offer ({rules})."
            raise PermissionError(message)
        for issue in verdict.issues:
            if issue.rule_id.startswith("guard.") and (issue.rule_id, issue.action_id) not in review.bound_guards:
                message = "Package review lacks a dispatch-time guard required by platform validation."
                raise PermissionError(message)
