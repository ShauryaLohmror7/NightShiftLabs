"""Source-linked planning for the installed Midnight Express package."""
import hashlib
import json
import re
from pathlib import Path

from nightshift.contracts import Action, Condition, ExperimentSpec, OperatorForm, Requirement, Span, WorkflowPlan
from nightshift.planning._validation import version_id

PACKAGE = Path(__file__).resolve().parents[2] / "w90-midnight-express"


def protocol_text() -> str:
    return (PACKAGE / "protocol.md").read_text(encoding="utf-8")


def protocol_digest() -> str:
    return hashlib.sha256(protocol_text().encode()).hexdigest()


def matches_protocol(text: str) -> bool:
    if "Midnight Express" not in text[:110]:
        return False
    return text.replace("\r\n", "\n").strip() == protocol_text().strip()


def extract_spec(experiment_id: str, text: str) -> ExperimentSpec:
    if not matches_protocol(text):
        raise ValueError("The submitted protocol differs from the Midnight Express package.")
    steps = re.findall(r"^\d+[.)][ \t]+([^\r\n]+)", text, re.M)
    if len(steps) != 10:
        raise ValueError("Midnight Express requires its ten source steps.")
    example = re.search(r"```json\s*(\{.*?\})\s*```", text, re.S)
    if not example:
        raise ValueError("Missing Midnight Express result schema.")
    offset = 0
    requirements = []
    for i, quote in enumerate(steps, 1):
        start = text.index(quote, offset)
        offset = start + len(quote)
        requirements.append(Requirement(requirement_id=f"step-{i}", source=Span(start=start, end=offset, quote=quote)))
    return ExperimentSpec(experiment_id=experiment_id, protocol_text=text, requirements=tuple(requirements),
                          output_keys=tuple(json.loads(example[1])))


def build_plan(spec: ExperimentSpec) -> WorkflowPlan:
    if not matches_protocol(spec.protocol_text):
        raise ValueError("The submitted protocol differs from the Midnight Express package.")

    def action(key, kind, op, steps, previous=(), resources=(), parameters=None, **extra):
        return Action(action_id=key, kind=kind, operation=op, parameters=parameters or {},
                      depends_on=previous, resources=resources, requirement_ids=tuple(f"step-{i}" for i in steps), **extra)

    def transfer(key, source, destination, steps, previous, when=None):
        return action(key, "device", "Transfer P1", steps, previous, ("PF400",),
                      {"plate": "P1", "from": source, "to": destination}, when=when)

    def branch(verdict):
        return Condition(action_id="classify", field="classification", equals=verdict)

    setup = OperatorForm(prompt="Confirm setup and scan the reference plate barcode.", fields_schema={
        "type": "object", "properties": {"barcode": {"type": "string", "minLength": 1},
                                         "initial_setup_confirmed": {"type": "boolean", "const": True}},
        "required": ["barcode", "initial_setup_confirmed"], "additionalProperties": False})
    actions = (
        action("setup", "operator", "Confirm setup and barcode", [1], form=setup),
        transfer("to_shaker", "IN_1", "BIOSHAKE", [2], ("setup",)),
        action("mix", "device", "Mix plate", [3], ("to_shaker",), ("BioShake",), {"rpm": 500, "duration_s": 3}),
        transfer("to_reader", "BIOSHAKE", "READER", [4], ("mix",)),
        action("read", "device", "Read absorbance", [5], ("to_reader",), ("Infinite 200 Pro",),
               {"wells": ["A2", "H11"], "wavelength_nm": 492}),
        action("classify", "compute", "Calculate mean and classify", [6, 7], ("read",),
               parameters={"required_wells": ["A2", "H11"], "maximum_od_per_well": 0.005, "missing_reading": "hold"}),
        transfer("sort_accepted", "READER", "OUT_1", [8], ("classify",), branch("ACCEPTED")),
        transfer("sort_review", "READER", "OUT_2", [8], ("classify",), branch("REVIEW_REQUIRED")),
        action("finish", "device", "Verify final workcell state", [9], ("sort_accepted", "sort_review"),
               ("PF400", "BioShake", "Infinite 200 Pro")),
        action("report", "compute", "Report measurements and placement", [10], ("finish",),
               parameters={"keys": list(spec.output_keys)}),
    )
    plan = WorkflowPlan(experiment_id=spec.experiment_id, plan_version="pending", actions=actions,
                        reason="Compiled from the installed Midnight Express protocol.",
                        evidence_ids=("protocol-sha256:" + protocol_digest(),))
    return plan.model_copy(update={"plan_version": version_id(spec, plan)})
