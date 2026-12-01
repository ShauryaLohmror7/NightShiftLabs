"""Canonical v1 wire models. Run python -m nightshift.contracts to export JSON Schema."""
from __future__ import annotations

import json
from datetime import timedelta
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, JsonValue,
    NonNegativeFloat, PositiveInt, StringConstraints, TypeAdapter, model_validator,
)

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Origin = Literal["local_mock", "platform", "replay"]
Unit = Literal["s", "ms", "min", "nm", "rpm", "g", "xg", "degC", "%", "mm", "N", "OD", "ng/mL", "OD/min"]
DeviceSet = Annotated[str, Field(pattern=r"^sim-([1-9]|10)$")]
Fields = dict[str, JsonValue]


def require_utc(value: AwareDatetime):
    if value.utcoffset() != timedelta(0):
        raise ValueError("use UTC")
    return value


UTC = Annotated[AwareDatetime, AfterValidator(require_utc)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, strict=True)


class Document(Model):
    schema_version: Literal["1"] = "1"


class Quantity(Model):
    value: float
    unit: Unit


class Span(Model):
    start: Annotated[int, Field(ge=0)]
    end: PositiveInt
    quote: Text


class Requirement(Model):
    requirement_id: Text
    source: Span
    quantity: Quantity | None = None


class ExperimentSpec(Document):
    experiment_id: Text
    protocol_text: Text
    requirements: Annotated[tuple[Requirement, ...], Field(min_length=1)]
    output_keys: tuple[Text, ...]
    ambiguities: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def check_sources(self):
        if len({r.requirement_id for r in self.requirements}) != len(self.requirements):
            raise ValueError("duplicate requirement ID")
        for r in self.requirements:
            s = r.source
            if s.end > len(self.protocol_text) or self.protocol_text[s.start:s.end] != s.quote:
                raise ValueError("source span must match original text")
        return self


class Window(Model):
    anchor_action_id: Text
    anchor_edge: Literal["start", "end"]
    earliest_s: NonNegativeFloat
    latest_s: NonNegativeFloat

    @model_validator(mode="after")
    def check_bounds(self):
        if self.latest_s < self.earliest_s:
            raise ValueError("inverted time window")
        return self


class Condition(Model):
    action_id: Text
    field: Text
    equals: str | float | bool


class OperatorForm(Model):
    prompt: Text
    fields_schema: Fields


class Action(Model):
    action_id: Text
    kind: Literal["device", "operator", "wait", "compute"]
    operation: Text
    parameters: Fields = Field(default_factory=dict)
    requirement_ids: tuple[Text, ...]
    depends_on: tuple[Text, ...] = ()
    resources: tuple[Text, ...] = ()
    expected_effects: Fields = Field(default_factory=dict)
    window: Window | None = None
    when: Condition | None = None
    repeat_until: Condition | None = None
    max_iterations: PositiveInt = 1
    form: OperatorForm | None = None

    @model_validator(mode="after")
    def check_kind(self):
        if (self.kind == "operator") != (self.form is not None):
            raise ValueError("operator actions require a form and only operators take forms")
        if self.kind == "device" and not self.resources:
            raise ValueError("device action needs a resource")
        if self.max_iterations != 1 and self.repeat_until is None:
            raise ValueError("repeated action needs an exit condition")
        return self


class WorkflowPlan(Document):
    experiment_id: Text
    plan_version: Text
    parent_version: Text | None = None
    reason: Text
    changed_action_ids: tuple[Text, ...] = ()
    evidence_ids: tuple[Text, ...] = ()
    actions: Annotated[tuple[Action, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def check_graph(self):
        if self.plan_version == self.parent_version:
            raise ValueError("self-parent revision")
        ids = {a.action_id for a in self.actions}
        if len(ids) != len(self.actions):
            raise ValueError("duplicate action ID")
        graph = TopologicalSorter()
        for a in self.actions:
            refs = set(a.depends_on)
            if a.when:
                refs.add(a.when.action_id)
            if a.window:
                refs.add(a.window.anchor_action_id)
            if a.repeat_until and a.repeat_until.action_id != a.action_id:
                refs.add(a.repeat_until.action_id)
            if refs - ids:
                raise ValueError("unknown action reference")
            graph.add(a.action_id, *refs)
        try:
            graph.prepare()
        except CycleError as exc:
            raise ValueError("cyclic plan") from exc
        return self


class DeviceCapability(Document):
    device_set: DeviceSet
    device_type: Text
    operation: Text
    parameters_schema: Fields
    declared_errors: tuple[Text, ...]
    source_ref: Text


class LabState(Document):
    timestamp: UTC
    source: Origin
    connection: Literal["connected", "stale", "disconnected"]
    plate_locations: dict[str, str | None]
    resource_states: Fields
    evidence_ids: tuple[Text, ...]


class ValidationIssue(Document):
    rule_id: Text
    severity: Literal["error", "warning", "unknown"]
    action_id: Text | None = None
    expected: JsonValue
    actual: JsonValue
    source_ref: Text
    remediation: Text


class ValidationResult(Document):
    plan_version: Text
    status: Literal["passed", "failed", "blocked"]
    issues: tuple[ValidationIssue, ...]

    @model_validator(mode="after")
    def check_verdict(self):
        if self.status == "passed" and any(i.severity != "warning" for i in self.issues):
            raise ValueError("unresolved issue prevents pass")
        if self.status != "passed" and not self.issues:
            raise ValueError("record the reason for the verdict")
        return self


class FaultScenario(Document):
    scenario_id: Text
    action_id: Text
    error: Text
    source_ref: Text
    expected_response: Literal["stop", "escalate", "recover"]
    source: Literal["local_mock"]


class Interval(Model):
    action_id: Text
    resources: tuple[Text, ...]
    start_s: NonNegativeFloat
    end_s: NonNegativeFloat

    @model_validator(mode="after")
    def check_bounds(self):
        if self.end_s < self.start_s:
            raise ValueError("inverted interval")
        return self


class Schedule(Document):
    plan_version: Text
    basis: Literal["estimated", "observed"]
    baseline: tuple[Interval, ...]
    intervals: tuple[Interval, ...]


class ExecutionEvent(Document):
    event_id: Text
    run_id: Text
    sequence: PositiveInt
    timestamp: UTC
    source: Origin
    kind: Text
    plan_version: Text
    action_id: Text | None = None
    device_id: Text | None = None
    plate_id: Text | None = None
    payload: Fields


class ExperimentResult(Document):
    experiment_id: Text
    run_id: Text
    plan_version: Text
    source: Origin
    run_status: Literal["completed", "stopped", "failed"]
    verification: Literal["passed", "failed", "unverified"]
    result: Fields
    evidence_by_requirement: dict[str, tuple[Text, ...]]

    @model_validator(mode="after")
    def check_evidence(self):
        if self.verification == "passed" and (
            self.run_status != "completed" or not self.result or not self.evidence_by_requirement
            or not all(self.evidence_by_requirement.values())
        ):
            raise ValueError("verified pass requires a completed result and evidence")
        return self


class ErrorEnvelope(Document):
    code: Text
    message: Text
    issues: tuple[ValidationIssue, ...] = ()


DOCUMENTS = (ExperimentSpec, WorkflowPlan, DeviceCapability, LabState, ValidationIssue,
             ValidationResult, FaultScenario, Schedule, ExecutionEvent, ExperimentResult, ErrorEnvelope)


def schema_catalog():
    adapter = TypeAdapter(ExperimentSpec | WorkflowPlan | DeviceCapability | LabState |
                          ValidationIssue | ValidationResult | FaultScenario | Schedule |
                          ExecutionEvent | ExperimentResult | ErrorEnvelope)
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **adapter.json_schema()}


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "contracts/v1/schema.json"
    path.write_text(json.dumps(schema_catalog(), indent=2, ensure_ascii=False) + "\n")
