"""Use A10's device-free backend for both the rehearsal and the final observed run."""

from uuid import uuid4

from nightshift.contracts import ErrorEnvelope, ValidationResult
from nightshift.orchestration import ObservationBatch

from ._verification import verify_reader


class Bench:
    def __init__(self, store, state, device_set, capabilities, record):
        self.store = store
        self.capabilities = capabilities
        self.state = state
        self.device_set = device_set
        self.record = record
        self.saved_versions = set()
        self.saved_spec = False

    def checkpoint(self, snapshot):
        if snapshot.spec is not None and not self.saved_spec:
            self.store.create_experiment(snapshot.experiment_id, snapshot.spec.protocol_text, "local_mock")
            self.store.save_spec(snapshot.spec)
            self.record("experiment_spec", snapshot.spec.model_dump(mode="json"))
            self.saved_spec = True
        for plan in snapshot.versions:
            if plan.plan_version not in self.saved_versions:
                self.store.append_plan(plan)
                self.record("plan_revision", plan.model_dump(mode="json"))
                self.saved_versions.add(plan.plan_version)

    def start(self, plan):
        from nightshift.local_execution import start_mock

        receipt = str(uuid4())
        self.store.create_run(receipt, plan.experiment_id, plan.plan_version, "local_mock")
        start_mock(self.store, receipt, plan, state=self.state, device_set=self.device_set)
        return receipt

    def mock(self, spec, plan, capabilities, state):
        receipt = self.start(plan)
        observed = self.observe(receipt, after=0)
        self.record("mock_rehearsal", observed.model_dump(mode="json"), source="local_mock")
        if observed.status != "completed":
            reason = next((e.payload.get("reason") for e in reversed(observed.events) if e.kind == "run.blocked"), None)
            return ErrorEnvelope(
                code="mock." + observed.status, message=reason or f"Local rehearsal is {observed.status}."
            )
        return ValidationResult(plan_version=plan.plan_version, status="passed", issues=())

    def submit(self, request):
        if request.mode != "local_mock":
            msg = "This runner accepts only local execution requests"
            raise PermissionError(msg)
        return self.start(request.plan)

    def observe(self, receipt, after):
        run = self.store.get_run(receipt)
        events = self.store.read_events(receipt, after=after, limit=max(1, self.store.latest_sequence(receipt)))
        return ObservationBatch(
            run_id=receipt,
            source=run["source"],
            status=run["status"],
            plan_version=run["plan_version"],
            events=tuple(events),
        )

    def verify(self, spec, plan, batch):
        # A10 invokes A14.verify_result on the completed action evidence, then commits the report
        # and events together. Retrieve that exact report, independently of the rehearsal's receipt.
        self.record("execution_observations", batch.model_dump(mode="json"), source="local_mock")
        report = self.store.get_report(batch.run_id)
        if report is None:
            return ErrorEnvelope(
                code="verification.missing", message="A14 evidence report is missing for the execution."
            )
        # Independently compare reader intent with observations. Preserve any stricter verdict from A10.
        mean_requested = "mean" in spec.output_keys or any(a.operation == "plate_mean" for a in plan.actions)
        if report.verification == "passed" and mean_requested:
            report = verify_reader(spec, plan, batch, report.result, self.capabilities)
        self.record("scientific_verification", report.model_dump(mode="json"), source="local_mock")
        return report
