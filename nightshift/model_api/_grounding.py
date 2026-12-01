"""Source-backed context shared by the two model stages."""

import json
import re
from dataclasses import dataclass

from pydantic import BaseModel, TypeAdapter

from nightshift.contracts import ExperimentSpec, Span, WorkflowPlan
from nightshift.intake import Comparison, Intake, OperatorInput, ResultShape, TimingConstraint, extract_intake

from ._requests import Blocked


# Supplement A03 only for a complete explicit list with a RESULT/OUTPUT label.
# Do not extract prose, JSON example values, nested keys or a question as a list.
_NAME = r"[A-Za-z_][A-Za-z_0-9]*"
_KEY = rf'(?:`{_NAME}`|"{_NAME}"|{_NAME})'
_SEPARATOR = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)"
_EXPLICIT_KEYS = re.compile(
    r"(?:(?:return|report|emit|output|log)\s+(?:an?\s+|the\s+)?)?"
    r"(?:the\s+)?(?:result|output)(?:\s+json)?(?:\s+object)?"
    r"\s+(?:(?:with|must\s+(?:contain|include)|contains?|includes?)\s+)?"
    r"(?:exactly\s+)?(?:(?:these|the)\s+)?(?:top[- ]level\s+)?(?:keys?|fields?)"
    rf"\s*(?:are\s+|named\s+|:\s*)(?P<keys>{_KEY}(?:{_SEPARATOR}{_KEY})*)\.?\s*",
    re.I,
)

# Only a standalone question about the list of key names is answered locally.
# Questions about meaning, units, nested fields, variants or conflicts survive.
_KEY_QUESTION = re.compile(
    r"(?=.*\b(?:result|output)\b)(?:which|what)(?:\s+(?:are\s+the|exact|top[- ]level|json|result|output))*"
    r"\s+(?:keys|key names|fields)"
    r"(?:\s+(?:should|must)\s+(?:the\s+)?(?:result|output)(?:\s+json)?(?:\s+object)?\s+"
    r"(?:contain|include))?\s*\?",
    re.I,
)

# Use exact scopes only for directly worded reads. A range, negative instruction
# or conditional is never converted to an explicit list by extracting its endpoints.
_WELL = r"[A-H](?:1[0-2]|[1-9])"
_READ = re.compile(
    r"(?:please\s+)?(?:read|measure)(?:\s+(?:the\s+)?absorbance)?(?:\s+of)?"
    rf"(?:\s+(?:only\s+)?(?:wells?\s+)?(?P<scope>all 96 wells|{_WELL}(?:{_SEPARATOR}{_WELL})*))?"
    r"(?:\s+at\s+(?P<nm>\d+(?:\.\d+)?)\s*nm)?(?P<once>\s+once)?[.;]?",
    re.I,
)
_WAVELENGTH = re.compile(
    r"(?:use\s+(?:a\s+|the\s+)?|set\s+(?:the\s+)?)?(?:measurement\s+)?wavelength"
    r"(?:\s*[:=]\s*|\s+(?:of|to|is)\s+)(\d+(?:\.\d+)?)\s*nm[.;]?",
    re.I,
)
_WELLS = re.compile(
    rf"(?:use|select)\s+(?:only\s+)?wells?\s+({_WELL}(?:{_SEPARATOR}{_WELL})*)[.;]?",
    re.I,
)

INTAKE_GUIDE = (
    "Review the clauses using source_facts. Cite only IDs in clauses. result_declarations contain the exact "
    "top-level keys even when a fenced example was excluded from clauses. These declarations specify output names, "
    "not measured values. Treat stated comparisons, well selections and time windows as requirements. "
    "Preserve genuine contradictions and missing scientific choices. Return questions=[] when nothing material "
    "is unresolved. Do not ask for a RESULT example, units for identifiers, unrelated device settings, "
    "or runtime observations that the protocol asks the device to produce. For an event absorbance read, "
    "fixed_reader_settings identifies the documented connector settings. Ask if the protocol conflicts with "
    "them. The measurement wavelength and the wells must come from the protocol."
)
PLANNING_GUIDE = (
    "Use source_facts with the original spec. Cover every requirement_id, including result declarations and intake "
    "citations of the same clause. Produce exactly spec.output_keys as external RESULT fields. Use the cited wells, "
    "units, comparison operators, time anchors and attempt limits as written. Never turn a bound into an observed "
    "value. A connector const may supply a fixed implementation setting only for a scientifically specified action. "
    "Never choose a sample, well set, wavelength, experimental threshold or exposure duration from catalog bounds. "
    "The absorbance read produces readings (well to measured OD) and wavelength_nm; plate_mean takes read_action_id "
    "and directly depends on that read. A single read can directly produce both readings and wavelength_nm. "
    "For quantity_bindings use the quantity requirement ID as key and the SDK argument name as value, including "
    "settings stated in another clause. List these IDs and the result declaration's ID in requirement_ids. "
    "Use questions when the requested science is genuinely underspecified."
)


class GroundingCorrection(BaseModel):
    question: str
    source: Span
    keys: tuple[str, ...] = ()
    wavelength_nm: float | None = None


@dataclass
class Grounding:
    intake: Intake
    shapes: tuple[ResultShape, ...]
    keys: tuple[str, ...]
    facts: dict

    @classmethod
    def from_protocol(cls, experiment_id: str, protocol: str, capabilities=()):
        intake = extract_intake(experiment_id, protocol)
        shapes = list(intake.result_shapes)
        parsed = {shape.source.start for shape in shapes}
        for clause in intake.clauses:
            if clause.source.start in parsed or "example" in clause.roles or "context" in clause.roles:
                continue
            match = _EXPLICIT_KEYS.fullmatch(clause.source.quote)
            if match:
                keys = tuple(k.strip('`"') for k in re.split(_SEPARATOR, match["keys"], flags=re.I))
                if len(set(keys)) == len(keys):
                    shapes.append(ResultShape(keys, clause.source))
        shapes.sort(key=lambda s: s.source.start)
        keys = tuple(dict.fromkeys(key for s in shapes for key in s.keys))
        clause_ids = {c.source.start: c.requirement_id for c in intake.clauses}
        facts = {
            "result_declarations": [
                {
                    "keys": list(s.keys),
                    "requirement_id": clause_ids[s.source.start],
                    "start": s.source.start,
                    "end": s.source.end,
                    "qualifier": s.qualifier.quote if s.qualifier else None,
                }
                for s in shapes
            ],
            "quantities": [r.model_dump(mode="json") for r in intake.spec.requirements if r.quantity],
            "comparisons": TypeAdapter(tuple[Comparison, ...]).dump_python(intake.comparisons, mode="json"),
            "time_windows": TypeAdapter(tuple[TimingConstraint, ...]).dump_python(intake.timings, mode="json"),
            "operator_inputs": TypeAdapter(tuple[OperatorInput, ...]).dump_python(intake.operator_inputs, mode="json"),
            "reads": [],
        }
        for cap in capabilities:
            if (cap.device_type, cap.operation) == ("reader", "measurement_controller.read_absorbance"):
                properties = cap.parameters_schema["properties"]
                fields = ("reference_wavelength", "bandwidth", "flashes", "settle_time", "plate_layout")
                facts["fixed_reader_settings"] = {
                    "source_ref": cap.source_ref,
                    "parameters": {k: properties[k] for k in fields if "const" in properties.get(k, {})},
                }
        for clause in intake.clauses:
            match = _READ.fullmatch(clause.source.quote) if "instruction" in clause.roles else None
            if match:
                scope = match["scope"]
                wells = None
                if scope and scope.lower() == "all 96 wells":
                    wells = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
                elif scope:
                    wells = re.split(_SEPARATOR, scope.upper(), flags=re.I)
                facts["reads"].append(
                    {
                        "requirement_id": clause.requirement_id,
                        "wells": wells,
                        "wavelength_nm": float(match["nm"]) if match["nm"] else None,
                        "once": bool(match["once"]),
                    }
                )
        # A separate, unqualified declaration can apply to one measurement. Keep
        # its citation. Never borrow another read's setting or a bandwidth.
        if len(facts["reads"]) == 1:
            read = facts["reads"][0]
            for key, pattern in (("wavelength_nm", _WAVELENGTH), ("wells", _WELLS)):
                declarations = [
                    (c, m[1])
                    for c in intake.clauses
                    if "instruction" in c.roles and (m := pattern.fullmatch(c.source.quote))
                ]
                if declarations and read[key] is None and len({v for _, v in declarations}) == 1:
                    c, value = declarations[0]
                    read[key] = (
                        float(value) if key == "wavelength_nm" else re.split(_SEPARATOR, value.upper(), flags=re.I)
                    )
                    read[f"{key}_source_id"] = c.requirement_id
        return cls(intake, tuple(shapes), keys, facts)

    def prepare(self, stage, kwargs):
        payload = json.loads(kwargs["input"])
        if stage == "intake":
            payload = {"clauses": payload}
        payload["source_facts"] = self.facts
        guide = INTAKE_GUIDE if stage == "intake" else PLANNING_GUIDE
        if stage == "planning" and kwargs.get("text", {}).get("format", {}).get("name") == "workflow_graph":
            guide = (
                "Use source_facts as evidence for source citations. Follow the node schema above. "
                "For a source_calls device command, plate_mean or a command with no arguments, set details_json "
                "to null. Use sources for clause IDs, after for prerequisites, and emit for requested output keys. "
                "Cite the associated result declaration. Choose only the scientifically specified operations."
            )
        return {
            **kwargs,
            "input": json.dumps(payload, ensure_ascii=False),
            "instructions": kwargs["instructions"] + "\n" + guide,
        }

    def reconcile(self, spec: ExperimentSpec):
        questions = []
        corrections = []
        single_shape = self.shapes and all(s.keys == self.shapes[0].keys and s.qualifier is None for s in self.shapes)
        explicit_question = any(
            "?" in c.source.quote and re.search(r"\b(result|output|keys|fields)\b", c.source.quote, re.I)
            for c in self.intake.clauses
        )
        for question in spec.ambiguities:
            if single_shape and not explicit_question and self.keys and _KEY_QUESTION.fullmatch(question.strip()):
                corrections.append(GroundingCorrection(question=question, keys=self.keys, source=self.shapes[0].source))
            else:
                questions.append(question)
        sources = {c.requirement_id: c.source for c in self.intake.clauses}
        for read in self.facts["reads"]:
            offset = sources[read["requirement_id"]].start
            local_question = f"Which wavelength applies to the plate read at offset {offset}?"
            if read["wavelength_nm"] is None:
                if local_question not in questions:
                    questions.append(f"Which measurement wavelength applies to {read['requirement_id']}?")
            elif "wavelength_nm_source_id" in read and local_question in questions:
                corrections.append(
                    GroundingCorrection(
                        question=local_question,
                        wavelength_nm=read["wavelength_nm"],
                        source=sources[read["wavelength_nm_source_id"]],
                    )
                )
                questions.remove(local_question)
            if read["wells"] is None:
                questions.append(f"Which wells should be measured for {read['requirement_id']}?")
        # Revalidate the canonical wire model, including each original source span.
        update = {**spec.model_dump(), "output_keys": self.keys or spec.output_keys, "ambiguities": tuple(questions)}
        return ExperimentSpec.model_validate(update), tuple(corrections)

    def check_plan(self, spec: ExperimentSpec, plan: WorkflowPlan) -> None:
        produced = {key for a in plan.actions for key in a.expected_effects.get("output_keys", [])}
        if produced != set(spec.output_keys):
            raise Blocked(code="grounding.outputs", message="Proposed RESULT fields differ from the declared keys.")
        measurements = [a for a in plan.actions if a.operation == "measurement_controller.read_absorbance"]
        read_clauses = {
            c.requirement_id
            for c in self.intake.clauses
            if "instruction" in c.roles
            and re.search(r"\b(?:read|reread|measure|read_absorbance)\b", c.source.quote, re.I)
        }
        for read in self.facts["reads"]:
            actions = [a for a in measurements if read["requirement_id"] in a.requirement_ids]
            if read["once"] and read_clauses == {read["requirement_id"]} and len(measurements) != 1:
                raise Blocked(code="grounding.read", message="The protocol specifies a single measurement.")
            if not actions or (read["once"] and (len(actions) != 1 or actions[0].max_iterations != 1)):
                raise Blocked(code="grounding.read", message="Read actions do not implement the cited instruction.")
            for action in actions:
                if read["wells"] is not None and set(action.parameters["wells"]) != set(read["wells"]):
                    raise Blocked(code="grounding.wells", message="Read wells differ from the protocol selection.")
                if read["wavelength_nm"] is not None and action.parameters["wavelength"] != read["wavelength_nm"]:
                    raise Blocked(code="grounding.wavelength", message="Read wavelength differs from the protocol.")
