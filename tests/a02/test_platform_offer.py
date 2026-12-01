"""Adapter tests with synthetic platform provenance, simulated reviews and a queue spy."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nightshift.capabilities import catalog
from nightshift.contracts import ExecutionEvent, LabState, ValidationResult
from nightshift.controller import platform
from nightshift.guardian import validate
from nightshift.intake import extract_spec
from nightshift.planning import build_plan
from nightshift.runner.handoff import (
    OperatorApproval,
    PackageIdentity,
    PackageReview,
    PlatformHandoff,
    PlatformObservation,
)
from nightshift.scheduling import schedule


@pytest.fixture
def case(tmp_path, monkeypatch):
    # Exercise A15's real digest over a tiny inert checkout, without opening its private state.
    slug = "w90-example"
    for file in (
        "shared/pyproject.toml",
        "shared/src/shared/example.py",
        "scripts/deploy.py",
        "scripts/run.py",
        f"{slug}/pyproject.toml",
    ):
        path = tmp_path / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# synthetic review fixture\n")
    monkeypatch.setattr(platform, "ROOT", tmp_path)
    scope = ("fixture", "sim-1")
    spec = extract_spec("experiment", "Read A2 at 492 nm. Compute the mean absorbance. RESULT keys: mean.")
    caps = catalog(scope[1])
    plan = build_plan(spec, caps)
    state = LabState(
        source="platform",
        timestamp=datetime.now(UTC),
        connection="connected",
        plate_locations={"synthetic-plate": "READER"},
        resource_states={"reader.carrier": "extended", "duration_estimates_s": {a.action_id: 1 for a in plan.actions}},
        evidence_ids=("synthetic-controller-observation",),
    )
    candidate = schedule(plan, state)
    verdict = validate(spec, plan, caps, state, schedule=candidate)
    assert verdict.status == "passed"
    identity = PackageIdentity(
        team=scope[0],
        device_set=scope[1],
        experiment_id=spec.experiment_id,
        plan_version=plan.plan_version,
        slug=slug,
        revision=platform.reviewed_revision(tmp_path, slug),
    )
    approval = OperatorApproval(operator="operator", approval_id="approval-01", package=identity)
    review = PackageReview(
        package=identity,
        binding="platform",
        spec=spec,
        plan=plan,
        schedule=candidate,
        package_check=ValidationResult(plan_version=plan.plan_version, status="passed", issues=()),
        bound_guards=tuple((i.rule_id, i.action_id) for i in verdict.issues if i.rule_id.startswith("guard.")),
    )
    observed = PlatformObservation(team=scope[0], device_set=scope[1], state=state)
    binding = PlatformHandoff(
        approved=Mock(return_value=(slug, identity.revision)),
        load_review=Mock(return_value=review),
        observe=Mock(return_value=observed),
        authorize=Mock(return_value=True),
    )
    receipt = {"source": "platform", "plan_version": plan.plan_version, "status": "queued", "run_id": "synthetic"}
    event = ExecutionEvent(
        event_id="queued",
        run_id="synthetic",
        sequence=1,
        timestamp=state.timestamp,
        source="platform",
        kind="queued",
        plan_version=plan.plan_version,
        payload={"workflow": slug, "revision": identity.revision},
    )
    writes = []

    def enqueue(actor, experiment_id, version, key):
        # Same order as the canonical A15 transaction. A refused lookup precedes the insert.
        binding(experiment_id, version)
        writes.append((actor, experiment_id, version, key))
        return receipt

    queue = SimpleNamespace(
        approved=binding,
        platform=SimpleNamespace(source="platform", assignment=scope),
        enqueue=Mock(side_effect=enqueue),
        events=Mock(return_value=[event]),
    )
    return SimpleNamespace(
        binding=binding,
        approval=approval,
        queue=queue,
        identity=identity,
        review=review,
        observed=observed,
        writes=writes,
        root=tmp_path,
    )


def test_scoped_verified_offer_only_enqueues(case):
    receipt = case.binding.offer(case.queue, actor="operator", approval=case.approval)
    assert receipt["status"] == "queued"
    assert case.writes == [("operator", "experiment", case.identity.plan_version, "offer:approval-01")]
    assert case.binding.approved.call_count == 2
    case.binding.authorize.assert_called_once_with("operator", case.approval)


@pytest.mark.parametrize(
    "reason",
    [
        "absent",
        "operator",
        "authorization",
        "queue_scope",
        "mock_queue",
        "registry",
        "changed_package",
        "wrong_version",
        "local_review",
        "review_slug",
        "review_verdict",
        "guard",
        "local_state",
        "wrong_state_scope",
        "guardian",
    ],
)
def test_unapproved_or_unverified_offer_never_enqueues(case, reason):
    b, q, approval, observed, review = case.binding, case.queue, case.approval, case.observed, case.review
    actor = "operator"
    if reason == "absent":
        approval = None
    elif reason == "operator":
        actor = "another"
    elif reason == "authorization":
        b.authorize.return_value = False
    elif reason == "queue_scope":
        q.platform.assignment = ("another-team", "sim-1")
    elif reason == "mock_queue":
        q.platform.source = "local_mock"
    elif reason == "registry":
        b.approved.return_value = (case.identity.slug, "b" * 64)
    elif reason == "changed_package":
        (case.root / case.identity.slug / "modified.py").write_text("# changed since review\n")
    elif reason == "wrong_version":
        b.load_review.return_value = review.model_copy(
            update={"schedule": review.schedule.model_copy(update={"plan_version": "other"})}
        )
    elif reason == "local_review":
        b.load_review.return_value = review.model_copy(update={"binding": "local_reader_mock"})
    elif reason == "review_slug":
        b.load_review.return_value = review.model_copy(
            update={"package": case.identity.model_copy(update={"slug": "w91-other"})}
        )
    elif reason == "review_verdict":
        b.load_review.return_value = review.model_copy(
            update={"package_check": review.package_check.model_copy(update={"status": "blocked"})}
        )
    elif reason == "guard":
        b.load_review.return_value = review.model_copy(update={"bound_guards": ()})
    elif reason == "local_state":
        b.observe.return_value = observed.model_copy(
            update={"state": observed.state.model_copy(update={"source": "local_mock"})}
        )
    elif reason == "wrong_state_scope":
        b.observe.return_value = observed.model_copy(update={"device_set": "sim-2"})
    elif reason == "guardian":
        b.observe.return_value = observed.model_copy(
            update={"state": observed.state.model_copy(update={"plate_locations": {}})}
        )
    with pytest.raises(PermissionError):
        b.offer(q, actor=actor, approval=approval)
    q.enqueue.assert_not_called()


def test_registry_changed_during_enqueue_refuses_before_insert(case):
    valid = (case.identity.slug, case.identity.revision)
    case.binding.approved.side_effect = [valid, ("w92-other", "0" * 64)]
    with pytest.raises(PermissionError, match="registry"):
        case.binding.offer(case.queue, actor="operator", approval=case.approval)
    assert case.writes == []


def test_replayed_receipt_for_another_digest_requires_reconciliation(case):
    event = case.queue.events.return_value[0]
    case.queue.events.return_value = [event.model_copy(update={"payload": event.payload | {"revision": "f" * 64}})]
    case.queue.enqueue.side_effect = None
    case.queue.enqueue.return_value = {
        "source": "platform",
        "plan_version": case.identity.plan_version,
        "run_id": "synthetic",
    }
    with pytest.raises(ValueError, match="Reconcile"):
        case.binding.offer(case.queue, actor="operator", approval=case.approval)
    assert case.writes == []


def test_local_compiler_product_cannot_be_offered_even_if_mislabeled(case):
    pkg = case.identity.slug.replace("-", "_")
    marker = case.root / case.identity.slug / "src" / pkg / "_mock_plan.py"
    marker.parent.mkdir(parents=True)
    marker.write_text("# A06 local package marker\n")
    identity = case.identity.model_copy(update={"revision": platform.reviewed_revision(case.root, case.identity.slug)})
    case.binding.approved.return_value = (identity.slug, identity.revision)
    case.binding.load_review.return_value = case.review.model_copy(update={"package": identity})
    approval = case.approval.model_copy(update={"package": identity})
    with pytest.raises(PermissionError, match="local reader"):
        case.binding.offer(case.queue, actor="operator", approval=approval)
    case.queue.enqueue.assert_not_called()
