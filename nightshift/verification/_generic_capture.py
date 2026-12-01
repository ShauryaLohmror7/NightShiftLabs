"""Describe the public capture when the verifier has no independent protocol calculation."""


def check_generic_capture(capture, audit):
    """Check capture facts only. Verdicts here describe the named evidence, never the assay."""
    controller = capture.get("controller_run_id")
    if "events" in capture:
        for field in ("controller_run_id", "experiment_id", "plan_version"):
            value = capture.get(field)
            if not isinstance(value, str) or not value.strip():
                msg = f"Missing replay identity for {field}"
                raise ValueError(msg)
    if "run_id" in capture and capture["run_id"] != controller:
        msg = "Conflicting controller run identity"
        raise ValueError(msg)
    for row in audit.rows:
        if row.get("run_id", controller) != controller:
            msg = "Conflicting controller run identity"
            raise ValueError(msg)
        if row.get("sdk_run_id", capture["platform_run_id"]) != capture["platform_run_id"]:
            msg = "Conflicting platform run identity"
            raise ValueError(msg)
        for field in ("controller_run_id", "experiment_id", "plan_version", "workflow_slug", "team_name", "device_set"):
            if field in row and row[field] != capture.get(field):
                msg = f"Conflicting capture identity for {field}"
                raise ValueError(msg)

    audit.note("capture.receipt", "passed", "A15 start or attachment receipt is present", audit.rows[:1])
    states = audit.events("run_state")
    if states:
        audit.note("capture.state", "passed", f"Latest exported run state is {states[-1]['status']}", states[-1:])
    else:
        audit.note("capture.state", "unverified", "No public run state is available")

    logs = audit.events("reported_result")
    if len(logs) > 1:
        audit.note("capture.result", "failed", "Multiple distinct RESULT logs are present", logs)
    elif audit.result is None:
        audit.note("capture.result", "unverified", "No public RESULT is available", logs)
    elif not audit.has_original:
        audit.note("capture.result", "unverified", "Only the public RESULT projection is available", logs)
    else:
        audit.note("capture.result", "passed", "Original RESULT JSON agrees with the indexed public object", logs)

    observations = [r for r in audit.rows if r["kind"] not in ("remote_identity", "run_state", "reported_result")]
    if observations:
        audit.note(
            "capture.observations", "passed", f"{len(observations)} additional public events are present", observations
        )
    audit.note("scientific_calculation", "unverified", "No protocol-specific independent calculation is available")
