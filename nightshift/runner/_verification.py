"""Recompute the reader/mean result from the source request and final execution's observed wells."""

from collections import Counter

from nightshift.planning import PlanningError, build_plan
from nightshift.verification import RequirementFinding, verify_result
from shared.library.science import plate_mean

READ = "measurement_controller.read_absorbance"


def verify_reader(spec, plan, batch, reported, caps):
    # The independent deterministic lowering gives an expected well selection even if a model
    # returned a different, valid set of wells. Comparisons use operation names, not generated IDs.
    try:
        intent = build_plan(spec, caps)
    except PlanningError:
        intent = None
    reads = [a for a in intent.actions if a.operation == READ] if intent else []
    checks = {}
    reducer = None
    supported = {READ, "plate_mean", "carrier_controller.extend", "carrier_controller.retract"}
    if (
        len(reads) == 1
        and all(a.operation in supported for a in intent.actions)
        and set(spec.output_keys) <= {"mean", "readings", "wavelength_nm"}
    ):
        reader = reads[0]

        def requirement_check(requirement_id):
            expected = Counter(a.operation for a in intent.actions if requirement_id in a.requirement_ids)

            def check(events):
                observed = [e for e in events if e.kind == "local.action_observed"]
                ids = tuple(e.event_id for e in observed)
                operations = Counter(e.payload["operation"] for e in observed)
                if not expected or not ids:
                    return RequirementFinding("unverified", ids)
                correct = all(operations[k] >= n for k, n in expected.items())
                return RequirementFinding("passed" if correct else "failed", ids)

            return check

        checks = {r.requirement_id: requirement_check(r.requirement_id) for r in spec.requirements}

        def reducer(events):
            (read,) = [e for e in events if e.kind == "local.action_observed" and e.payload["operation"] == READ]
            actual = read.payload["outputs"]
            wells = reader.parameters["wells"]
            settings = read.payload["parameters"]
            if (
                set(settings["wells"]) != set(wells)
                or set(actual["readings"]) != set(wells)
                or actual["wavelength_nm"] != reader.parameters["wavelength"]
                or {k: v for k, v in settings.items() if k != "wells"}
                != {k: v for k, v in reader.parameters.items() if k != "wells"}
            ):
                return {}, "failed"
            fields = {
                "readings": actual["readings"],
                "wavelength_nm": actual["wavelength_nm"],
                "mean": plate_mean(actual["readings"], wells),
            }
            expected = {key: fields[key] for key in spec.output_keys}
            return expected, "passed"

    return verify_result(
        spec,
        plan,
        run_id=batch.run_id,
        source=batch.source,
        run_status=batch.status,
        reported=reported,
        events=batch.events,
        checks=checks,
        recompute=reducer,
    )
