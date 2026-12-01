"""HTTP-only v1 envelopes; scientific documents come from the frozen catalog."""

from typing import Literal

from pydantic import model_validator

from nightshift.contracts import (
    ExperimentSpec, FaultScenario, Fields, Model, OperatorForm, Origin, Text, WorkflowPlan,
)

Mode = Literal["local_mock", "platform"]
RunStatus = Literal["queued", "running", "awaiting_operator", "completed", "stopped", "failed", "blocked"]


class CreateExperiment(Model):
    protocol_text: Text
    mode: Mode


class Experiment(CreateExperiment):
    experiment_id: Text


class ExperimentSummary(Model):
    experiment_id: Text
    title: Text
    mode: Mode


class EvaluationRecord(Model):
    evaluation_id: int
    experiment_id: Text
    plan_version: Text
    kind: Literal["validation", "stress_test", "schedule"]
    recorded_at: Text
    result: Fields


class ExperimentDetail(Experiment):
    spec: ExperimentSpec | None


class Revision(Model):
    parent_version: Text | None = None
    reason: Text | None = None

    @model_validator(mode="after")
    def check_revision(self):
        if self.model_fields_set and (self.parent_version is None or self.reason is None):
            raise ValueError("Supply both parent_version and reason for a revision")
        return self


class Versions(Model):
    versions: tuple[WorkflowPlan, ...]


class VersionRequest(Model):
    plan_version: Text


class ScenarioOutcome(Model):
    scenario: FaultScenario
    outcome: Literal["passed", "failed", "blocked"]
    evidence_ids: tuple[Text, ...]


class StressResult(VersionRequest):
    source: Literal["local_mock"]
    scenarios: tuple[ScenarioOutcome, ...]


class RunReceipt(VersionRequest):
    run_id: Text
    source: Origin
    status: RunStatus


class RunContext(RunReceipt):
    experiment_id: Text


class PendingForm(OperatorForm):
    form_id: Text


class RunSnapshot(RunReceipt):
    pending_form: PendingForm | None

    @model_validator(mode="after")
    def check_pending(self):
        if (self.status == "awaiting_operator") != (self.pending_form is not None):
            raise ValueError("Only a run awaiting an operator has a pending form")
        return self


class OperatorResponse(Model):
    form_id: Text
    answers: Fields
