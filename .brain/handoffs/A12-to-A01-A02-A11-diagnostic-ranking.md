# A12 diagnostic ranking for the archive, event stream and UI

`nightshift.recovery.rank_hypotheses(capability, assumptions, observations)` is a synchronous, local calculation. It returns a plain JSON-ready dictionary. It accepts a v1 DeviceCapability from A05 and restricts candidate names to its declared errors. Each call describes one fault incident at one command site.

```python
from nightshift.recovery import DiagnosisAssumptions, FeatureObservation, rank_hypotheses

report = rank_hypotheses(
    capability,
    DiagnosisAssumptions(
        source=assumption_source,
        priors=prior_by_fault,
        likelihoods=probability_true_by_feature_and_fault,
    ),
    [FeatureObservation(feature=name, value=value, evidence_id=event_id)
     for name, value, event_id in incident_observations],
)
```

**Inputs.** The caller supplies and labels the assumption set. Priors over the chosen faults sum to one. Each likelihood row gives P(feature=true | fault) for each candidate. The model assumes the candidates are mutually exclusive and the named features are conditionally independent given a fault. Use one feature for equivalent signals. A false observation uses the complementary probability. Null contributes no likelihood. Repeated reports of one feature count once and retain their evidence IDs. Group observations by incident before calling, including when a device state changes across attempts. Malformed probabilities, extra likelihood columns and faults outside the supplied capability raise ValueError.

**Result.** The report contains `role`, `schema_version`, device/operation `scope` and its document reference, the full `assumptions` table and source, original `evidence`, `conclusion`, `reason` and `ranking`. Each ranking entry contains `hypothesis` and `posterior`, conditional on the supplied candidates and assumptions. There are no built-in probability values.

| Conclusion | Reason | Display |
| --- | --- | --- |
| ranked | informative_evidence | Show the conditional ranking and assumption source. |
| unknown | tied_leaders, uninformative_evidence | Show the normalized distribution with the reason for uncertainty. |
| unknown | insufficient_evidence, missing_likelihoods, contradictory_observations, impossible_evidence | Show the reason, observations and assumptions. The ranking is empty. |

Likelihoods are accumulated in log space. An absolute log-odds difference up to 1e-12 is treated as numerical equality when detecting ties or unchanged odds. This tolerance handles floating-point roundoff.

**Binding.** A02/A11 should obtain the authoritative action from the existing recovery policy. An archive or diagnostic event can carry `payload["diagnosis"] = report`. B03 can assign that event its own ID and sequence, keeping the run, action, plan version and provenance of the parent incident. B08/B13 can link each observation to its recorded event and show the reported conclusion. Callers can omit the optional diagnostic report when they have no assumptions. The report carries no action or permission to resume.

**Local evidence.** The unit tests include the hand-calculated posterior of 18/19, tiny likelihood products, impossible evidence, contradictory observations, ties and evidence duplication. Two tests round-trip the report through ExecutionEvent and keep a validation stop or an unknown-outcome escalation even under a posterior of 1.0. Exact commands and results are in `.brain/status/A12.json`.
