"""Recompute the local RESULT from the committed operator and instrument observations."""

from collections import defaultdict

from shared.library.science import validated_readings

from nightshift.verification import RequirementFinding, verify_result

from ._operations import READ, SETTINGS, SHAKE, WASH, ordered, reduce_action, require, schema_valid

OBSERVATION = "local.action_observed"


def project(spec, actions, outputs):
    result = {}
    for action in actions:
        if action.action_id not in outputs:
            continue
        for key in action.expected_effects.get("output_keys", []):
            require(key not in result, f"Multiple active producers for result field {key}")
            require(key in outputs[action.action_id], f"No observed output for result field {key}")
            result[key] = outputs[action.action_id][key]
    require(set(result) == set(spec.output_keys), "Observed result fields differ from the original specification")
    return result


def _check_action(action, linked):
    """Check the observation against the form, selected wells, or resulting fixture state."""
    observed = [e for e in linked if e.kind == OBSERVATION]
    if len(observed) != 1:
        return RequirementFinding("unverified", ())
    event = observed[0]
    values = event.payload["outputs"]
    ids = [event.event_id]
    valid = event.payload["operation"] == action.operation and event.payload["parameters"] == action.parameters
    if action.kind == "operator":
        answers = [e for e in linked if e.kind == "operator.answered" and e.sequence < event.sequence]
        if not answers:
            return RequirementFinding("unverified", tuple(ids))
        ids.append(answers[-1].event_id)
        valid &= values == answers[-1].payload["answers"] and schema_valid(action.form.fields_schema, values)
    move = action.expected_effects.get("plate_move")
    if move or action.operation in SETTINGS:
        snapshots = [
            e for e in linked if e.kind == "lab_state.observed" and event.event_id in e.payload["evidence_ids"]
        ]
        if len(snapshots) != 1:
            return RequirementFinding("unverified", tuple(ids))
        state = snapshots[0]
        ids.append(state.event_id)
        if move:
            valid &= state.payload["plate_locations"].get(move["plate"]) == move["to"]
        else:
            _, key, expected = SETTINGS[action.operation]
            valid &= state.payload["resource_states"].get(key) == expected
            if key == "reader.carrier":
                valid &= values.get("carrier_retracted") is (expected == "retracted")
    elif action.operation == READ:
        try:
            validated_readings(values["readings"], action.parameters["wells"])
        except (ValueError, KeyError):
            valid = False
        valid &= bool(event.plate_id) and values.get("wavelength_nm") == action.parameters["wavelength"]
    elif action.operation == SHAKE:
        valid &= bool(event.plate_id) and values.get("speed_rpm") == action.parameters["speed"]
        valid &= values.get("simulated_duration_s") == action.parameters["duration"]
    elif action.kind == "wait":
        valid &= values.get("simulated_duration_s") == action.parameters["duration_s"]
    return RequirementFinding("passed" if valid else "failed", tuple(ids))


def make_report(spec, plan, run_id, events):
    actions = ordered(plan)
    by_id = {a.action_id: a for a in actions}
    observed = [e for e in events if e.kind == OBSERVATION]
    outputs = {e.action_id: e.payload["outputs"] for e in observed}
    reported = project(spec, actions, outputs)

    def recompute(evidence):
        values = {}
        verdict = "passed"
        for e in evidence:
            if e.kind != OBSERVATION:
                continue
            action = by_id[e.action_id]
            if action.kind == "compute":
                reduced = reduce_action(action, values, by_id)
                if reduced != e.payload["outputs"] or (action.operation == WASH and not reduced["passed"]):
                    verdict = "failed"
                values[e.action_id] = reduced
            else:
                values[e.action_id] = e.payload["outputs"]
        return project(spec, actions, values), verdict

    def check(linked):
        by_action = defaultdict(list)
        for event in linked:
            by_action[event.action_id].append(event)
        findings = [
            _check_action(by_id[key], rows)
            for key, rows in by_action.items()
            if not any(e.kind == "action.skipped" for e in rows)
        ]
        verdicts = {finding.verdict for finding in findings}
        verdict = "failed" if "failed" in verdicts else "passed" if verdicts == {"passed"} else "unverified"
        return RequirementFinding(verdict, tuple(eid for finding in findings for eid in finding.event_ids))

    return verify_result(
        spec,
        plan,
        run_id=run_id,
        source="local_mock",
        run_status="completed",
        reported=reported,
        events=events,
        checks={r.requirement_id: check for r in spec.requirements},
        recompute=recompute,
    )
