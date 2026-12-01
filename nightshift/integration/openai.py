"""Opt-in B02 planning callbacks backed by A05 Responses and an experiment evidence journal."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from inspect import iscoroutinefunction
import json

from nightshift.api.errors import Problem
from nightshift.api.services import Services
from nightshift.contracts import ValidationIssue
from nightshift.evidence import ArtifactArchive
from nightshift.evidence.archive import locked
from nightshift.model_api import Budget, Composition, compose_protocol


@contextmanager
def _journal_errors() -> Iterator[None]:
    try:
        yield
    except (OSError, KeyError, TypeError, ValueError):
        raise Problem(503, "model.journal", "Inspect the server planning journal before retrying.") from None


def _stream(experiment_id):
    return "planning-" + sha256(experiment_id.encode()).hexdigest()


def _provenance(result, entry, plan=None):
    revision = plan is not None and plan.parent_version is not None
    initial_origin = "a05_event_planner" if result.plan else "a05_composition"
    requests = []
    for receipt in result.requests:
        evidence = "injected"
        if result.transport == "openai_responses":
            evidence = "response_received" if receipt.response_id else "unconfirmed"
        requests.append({**receipt.model_dump(mode="json"), "provider_evidence": evidence})
    return ValidationIssue(
        rule_id="integration.model_provenance",
        severity="warning",
        expected="A planning receipt and a separate state review before execution.",
        actual={
            "origin": "a04_guardian_repair" if revision else initial_origin,
            "source": "local_mock" if revision else entry["source"],
            "composition_source": entry["source"],
            "transport": result.transport,
            "model": result.model,
            "status": result.status,
            "stage": result.stage,
            "provider_evidence": "injected"
            if result.transport == "injected"
            else ("response_received" if entry["source"] == "openai" else "unconfirmed"),
            "device_set": result.device_set,
            "protocol_sha256": result.protocol_sha256,
            "catalog_sha256": result.catalog_sha256,
            "initial_plan_version": result.plan.plan_version if result.plan else None,
            "parent_version": plan.parent_version if plan else None,
            "plan_version": plan.plan_version if plan else None,
            "initial_requests": requests,
            "questions": list(result.spec.ambiguities) if result.spec else [],
        },
        source_ref=f"{entry['run_id']}/{entry['sequence']}#{entry['sha256']}",
        remediation="Review the initial request receipts and the Guardian findings for the selected version.",
    )


def _blocked(result, entry):
    error = result.error
    dependency = error.code.startswith(("dependency.", "model.", "usage.", "scope.device_set"))
    raise Problem(503 if dependency else 422, error.code, error.message, (*error.issues, _provenance(result, entry)))


def openai_planning_services(
    services: Services,
    *,
    device_set: str,
    model: str,
    budget: Budget,
    journal: ArtifactArchive,
    use_openai: bool = False,
    client=None,
) -> Services:
    """Bind server-selected planning to an existing local service set and retain its execution callbacks.

    Only literal True opts in. A supplied Responses client is server-owned and
    attributed to injected transport. Otherwise A05 creates the official client
    from the server environment. A budget covers one immutable experiment.
    """
    if use_openai is not True:
        return services
    if services.validate is None or services.plan is None:
        raise Problem(503, "model.dependencies", "Install local Guardian and deterministic revision services.")
    if not isinstance(budget, Budget) or not isinstance(model, str) or not model.strip():
        raise Problem(503, "model.configuration", "Configure an explicit model and per-experiment Budget.")
    create = None
    if client is not None:
        try:
            create = client.with_options(max_retries=0, timeout=budget.request_timeout).responses.create
            if not callable(create) or iscoroutinefunction(create):
                raise TypeError
        except (AttributeError, TypeError, ValueError):
            raise Problem(503, "model.client", "Supply a synchronous server-side OpenAI Responses client.") from None

    def lookup(experiment_id, protocol, *, admit=False):
        stream = _stream(experiment_id)
        digest = sha256(protocol.encode()).hexdigest()
        # Admission is atomic across threads, processes and Services instances.
        # Release this lock before the provider call. An interrupted attempt
        # remains visible and cannot automatically spend the budget a second time.
        with _journal_errors(), locked(journal.root / "planning-locks" / stream):
            history = list(journal.read(stream))
            if history:
                start = history[0][1]
                if (start["protocol_sha256"], start["device_set"]) != (digest, device_set):
                    raise Problem(409, "model.context", "The recorded protocol or device scope differs.")
                for entry, payload in history:
                    if entry["kind"] == "model.composition":
                        result = Composition.model_validate_json(json.dumps(payload))
                        return result, entry
                raise Problem(409, "model.pending", "Inspect the pending attempt and reconcile its outcome.")
            if not admit:
                return None
            journal.record(
                stream,
                "model.started",
                {
                    "experiment_id": experiment_id,
                    "protocol_sha256": digest,
                    "device_set": device_set,
                    "model": model,
                    "budget": budget.model_dump(mode="json"),
                    "transport": "injected" if client is not None else "openai_responses",
                },
                source="development",
            )
        result = compose_protocol(
            experiment_id,
            protocol,
            model=model,
            device_set=device_set,
            budget=budget,
            create_response=create,
            use_openai=True,
        )
        observed = result.transport == "openai_responses" and any(r.response_id for r in result.requests)
        with _journal_errors():
            entry = journal.record(stream, "model.composition", result, source="openai" if observed else "development")
        return result, entry

    def extract_spec(experiment_id, protocol):
        result, entry = lookup(experiment_id, protocol, admit=True)
        if result.spec is None:
            _blocked(result, entry)
        return result.spec

    def belongs_to_attempt(candidate, result, entry):
        if candidate == result.plan:
            return True
        with _journal_errors():
            return any(
                e["kind"] == "model.revision_candidate"
                and record["plan_version"] == candidate.plan_version
                and record["parent_version"] == candidate.parent_version
                and record["composition_sha256"] == entry["sha256"]
                for e, record in journal.read(entry["run_id"])
            )

    def plan(spec, previous, reason):
        attempt = lookup(spec.experiment_id, spec.protocol_text)
        if attempt is None:
            if previous is not None:
                # A pre-opt-in plan keeps its original deterministic revision path.
                return services.plan(spec, previous, reason)
            raise Problem(409, "model.missing", "Create a new experiment to start model-backed intake.")
        result, entry = attempt
        if result.status == "blocked":
            _blocked(result, entry)
        if result.spec != spec:
            raise Problem(409, "model.spec", "The stored experiment spec differs from the journaled intake.")
        if previous is None:
            return result.plan
        if not belongs_to_attempt(previous, result, entry):
            raise Problem(409, "model.lineage", "Review the parent version against the recorded model attempt.")
        candidate = services.plan(spec, previous, reason)
        with _journal_errors():
            journal.record(
                entry["run_id"],
                "model.revision_candidate",
                {
                    "parent_version": previous.plan_version,
                    "plan_version": candidate.plan_version,
                    "reason": candidate.reason,
                    "evidence_ids": candidate.evidence_ids,
                    "composition_sha256": entry["sha256"],
                    "origin": "a04_guardian_repair",
                },
                source="local_mock",
            )
        return candidate

    def validate(spec, candidate):
        verdict = services.validate(spec, candidate)
        attempt = lookup(spec.experiment_id, spec.protocol_text)
        if attempt is None:
            return verdict
        result, entry = attempt
        # Attribute only a candidate emitted by these callbacks. Older or
        # separately imported graphs retain their own evidence.
        if result.spec != spec or result.plan is None:
            return verdict
        if not belongs_to_attempt(candidate, result, entry):
            return verdict
        issue = _provenance(result, entry, candidate)
        return verdict.model_copy(update={"issues": (*verdict.issues, issue)})

    return replace(services, extract_spec=extract_spec, plan=plan, validate=validate)
