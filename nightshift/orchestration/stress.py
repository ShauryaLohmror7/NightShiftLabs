"""Decode the frozen stress-test response without discarding the local scenario evidence."""

import json
from typing import Literal

from nightshift.contracts import FaultScenario, Model, Text, ValidationIssue, ValidationResult


class _Outcome(Model):
    scenario: FaultScenario
    outcome: Literal["passed", "failed", "blocked"]
    evidence_ids: tuple[Text, ...]


class StressReport(Model):
    plan_version: Text
    source: Literal["local_mock"]
    scenarios: tuple[_Outcome, ...]

    @classmethod
    def from_wire(cls, data: dict):
        return cls.model_validate_json(json.dumps(data, allow_nan=False))

    def verdict(self, action_ids: set[str]) -> ValidationResult:
        issues = []
        seen = set()
        for row in self.scenarios:
            scenario = row.scenario
            if scenario.action_id not in action_ids or scenario.scenario_id in seen:
                msg = "unbound or duplicate scenario"
                raise ValueError(msg)
            seen.add(scenario.scenario_id)
            if row.outcome != "passed" or not row.evidence_ids:
                issues.append(
                    ValidationIssue(
                        rule_id="chaos.scenario",
                        severity="error" if row.outcome == "failed" and row.evidence_ids else "unknown",
                        action_id=scenario.action_id,
                        expected=scenario.expected_response,
                        actual={
                            "scenario_id": scenario.scenario_id,
                            "outcome": row.outcome,
                            "evidence_ids": list(row.evidence_ids),
                        },
                        source_ref=scenario.source_ref,
                        remediation="Inspect the local fault evidence and retest the affected action.",
                    )
                )
        if not self.scenarios:
            issues.append(
                ValidationIssue(
                    rule_id="chaos.coverage",
                    severity="unknown",
                    expected="local fault evidence",
                    actual=[],
                    source_ref="stress-test",
                    remediation="Supply the selected scenario outcomes.",
                )
            )
        status = "blocked" if any(i.severity == "unknown" for i in issues) else "failed" if issues else "passed"
        return ValidationResult(plan_version=self.plan_version, status=status, issues=tuple(issues))
