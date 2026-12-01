"""Rank documented device faults from caller-supplied binary evidence assumptions."""

from collections.abc import Sequence
from math import exp, fsum, inf, isclose, log, log1p
from typing import Annotated

from pydantic import Field, JsonValue, model_validator

from nightshift.contracts import DeviceCapability, Model, Text

Probability = Annotated[float, Field(ge=0, le=1)]
# Absolute tolerance in log space compares odds to one, independent of evidence count.
LOG_ODDS_TOLERANCE = 1e-12


class DiagnosisAssumptions(Model):
    """Supply P(H) and P(feature=True | H) for competing explanations at one command site."""

    source: Text
    priors: dict[Text, Probability]
    likelihoods: dict[Text, dict[Text, Probability]]

    @model_validator(mode="after")
    def check_table(self):
        if self.priors and not isclose(fsum(self.priors.values()), 1, abs_tol=1e-12, rel_tol=0):
            msg = "The supplied hypothesis priors must sum to one"
            raise ValueError(msg)
        if any(row.keys() - self.priors.keys() for row in self.likelihoods.values()):
            msg = "Every likelihood must refer to a hypothesis with a supplied prior"
            raise ValueError(msg)
        return self


class FeatureObservation(Model):
    """Record a feature for one incident. Null means its value is unknown."""

    feature: Text
    value: bool | None
    evidence_id: Text


def _log_likelihood(probability: float, observed: bool) -> float:
    if observed:
        return log(probability) if probability else -inf
    return log1p(-probability) if probability < 1 else -inf


def rank_hypotheses(
    capability: DeviceCapability, assumptions: DiagnosisAssumptions, observations: Sequence[FeatureObservation]
) -> dict[str, JsonValue]:
    """Return a JSON-ready diagnostic report for the caller's single command incident.

    The hypothesis set is conditioned on the supplied catalog subset. Features are
    assumed conditionally independent given each hypothesis. Repeated observations
    of the same feature for this incident contribute one likelihood factor.
    """
    # Wire models freeze field assignments, but callers can still edit nested dictionaries.
    assumptions = DiagnosisAssumptions.model_validate(assumptions.model_dump())
    priors = assumptions.priors
    if priors.keys() - set(capability.declared_errors):
        msg = "Hypotheses must be declared errors of the supplied device and operation"
        raise ValueError(msg)
    report: dict[str, JsonValue] = {
        "schema_version": "1",
        "role": "advisory_diagnosis",
        "scope": {
            "device_set": capability.device_set,
            "device_type": capability.device_type,
            "operation": capability.operation,
            "document_ref": capability.source_ref,
        },
        "assumptions": {
            **assumptions.model_dump(mode="json"),
            "basis": "caller_supplied_assumptions",
            "model": "Posterior within the supplied, mutually exclusive faults. "
            "Binary features are conditionally independent given each fault.",
            "likelihood_definition": "P(feature is true | hypothesis)",
        },
        "evidence": [observation.model_dump(mode="json") for observation in observations],
        "conclusion": "unknown",
        "reason": "insufficient_evidence",
        "ranking": [],
    }

    features: dict[str, bool] = {}
    for observation in observations:
        if observation.value is None:
            continue
        if observation.feature in features and features[observation.feature] != observation.value:
            return {**report, "reason": "contradictory_observations"}
        features[observation.feature] = observation.value
    if not features or not priors:
        return report
    if any(priors.keys() - assumptions.likelihoods.get(feature, {}).keys() for feature in features):
        return {**report, "reason": "missing_likelihoods"}

    evidence_scores = {
        fault: fsum(_log_likelihood(assumptions.likelihoods[name][fault], value) for name, value in features.items())
        for fault in priors
    }
    log_weights = {fault: log(prior) + evidence_scores[fault] if prior else -inf for fault, prior in priors.items()}
    peak = max(log_weights.values())
    if peak == -inf:
        return {**report, "reason": "impossible_evidence"}

    weights = {fault: exp(weight - peak) for fault, weight in log_weights.items()}
    total = fsum(weights.values())
    order = sorted(priors, key=lambda fault: (-log_weights[fault], fault))
    report["ranking"] = [{"hypothesis": fault, "posterior": weights[fault] / total} for fault in order]
    # Identical likelihoods leave the odds equal to the prior odds. A large prior
    # alone gives no diagnostic information, even if it puts one hypothesis first.
    active_scores = [score for fault, score in evidence_scores.items() if priors[fault] > 0]
    if isclose(min(active_scores), max(active_scores), abs_tol=LOG_ODDS_TOLERANCE, rel_tol=0):
        return {**report, "reason": "uninformative_evidence"}
    if len(order) > 1 and isclose(peak, log_weights[order[1]], abs_tol=LOG_ODDS_TOLERANCE, rel_tol=0):
        return {**report, "reason": "tied_leaders"}
    return {**report, "conclusion": "ranked", "reason": "informative_evidence"}
