"""Update the level register only from the capture published under the controller export lock."""

import hashlib
import json
import sqlite3
from contextlib import closing

from nightshift.contracts import ExperimentResult
from nightshift.evidence import LevelRegister


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def bind_verification(capture, report: ExperimentResult | None):
    """Bind a trusted verifier's report to its exact inputs. On a changed snapshot require a fresh report."""
    if report is None:
        return
    basis = digest(capture)
    if not isinstance(report, ExperimentResult):
        raise ValueError("Expected an independent ExperimentResult")
    if (
        report.source != "platform"
        or report.run_id != capture["controller_run_id"]
        or report.plan_version != capture["plan_version"]
        or report.experiment_id != capture["experiment_id"]
        or report.run_status != "completed"
        or capture["terminal_state"] != "COMPLETED"
        or not isinstance(capture["reported_result"], dict)
        or digest(report.result) != digest(capture["reported_result"])
    ):
        raise ValueError("Verifier report has different run, plan, outcome or source")
    if report.verification == "unverified":
        return
    ids = {i for requirement in report.evidence_by_requirement.values() for i in requirement}
    observations = {
        e["event_id"] for e in capture["events"] if e["kind"] not in ("remote_identity", "run_state", "reported_result")
    }
    if not ids or not ids.issubset(observations):
        raise ValueError("Independent verdict lacks matching run observations")
    capture["scientific_verdict"] = report.verification
    capture["verification"] = report.verification
    capture["verification_evidence"] = {
        "capture_sha256": basis,
        "report_sha256": digest(report.model_dump(mode="json")),
        "evidence_ids": sorted(ids),
    }


def sync_register(root, database, capture):
    status = capture["workflow_status"]
    if status in ("RUNNING", "QUEUED", "SCHEDULED", "PENDING"):
        stage = "executing"
    elif status in ("PAUSED", "AWAITING_INPUT"):
        stage = "awaiting_operator"
    elif status in ("FAILED", "CRASHED", "CANCELLED"):
        stage = "failed"
    elif status == "COMPLETED" and isinstance(capture["reported_result"], dict):
        stage = "completed"
    else:
        return  # insufficient evidence for a stage transition
    register = LevelRegister(root / "evidence")
    level = capture["level"]
    try:
        old = register.get(level)
    except FileNotFoundError:
        old = {"revision": 0}
    remote = capture["platform_run_id"]
    prior_run = old.get("platform_run_id")
    if prior_run and prior_run != remote:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            order = dict(
                db.execute("SELECT remote,rowid FROM controller_jobs WHERE remote IN (?,?)", (remote, prior_run))
            )
        if prior_run not in order or order[remote] <= order[prior_run]:
            return  # An older job cannot take over a level's current status.
    ref = f"platform/level-{level}/{remote}.json"
    args = dict(
        source="platform",
        platform_run_id=remote,
        evidence_refs=[f"{ref}#sequence={capture['timeline'][-1]['sequence']}"],
    )
    verified = stage == "completed" and capture["scientific_verdict"] in ("passed", "failed")
    if not (verified and old.get("stage") == "verified" and prior_run == remote):
        old = register.update(
            level, stage, reason=f"Controller observed {status}", expected_revision=old["revision"], **args
        )
    if verified:
        args["evidence_refs"].append("sha256:" + capture["verification_evidence"]["report_sha256"])
        register.update(
            level,
            "verified",
            reason="Independent scientific verification: " + capture["scientific_verdict"],
            expected_revision=old["revision"],
            **args,
        )
