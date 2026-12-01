"""Resolve the seven A01 development manifests and only their content-addressed public objects."""

import hashlib
import json
import re
from pathlib import Path

from nightshift.storage._data import check_content


SHA256 = re.compile(r"[a-f0-9]{64}")
REVISION = re.compile(r"[a-f0-9]{40}")
PACKAGE = re.compile(r"w[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*")


def checked_file(root: Path, relative: Path) -> bytes:
    path = root / relative
    if path.resolve() != root.resolve() / relative:
        raise ValueError("Invalid archive path")
    return path.read_bytes()


def published_artifacts(root: Path, level: int):
    if not 1 <= level <= 7:
        raise FileNotFoundError
    archive = root / "evidence" / "development"
    pointer = json.loads(checked_file(archive, Path(f"level-{level}/artifacts.json")))
    if (pointer["schema_version"] != "1" or pointer["level"] != level or pointer["source"] != "development"
            or pointer["kind"] != "workflow.source_manifest" or not REVISION.fullmatch(pointer["git_revision"])):
        raise ValueError("Invalid manifest identity")
    objects = {}
    links = []

    def object_record(ref, kind, source, label):
        digest = ref["sha256"]
        if not SHA256.fullmatch(digest) or (ref["kind"], ref["source"]) != (kind, source):
            raise ValueError("Invalid artifact descriptor")
        rel = Path("objects", digest[:2], digest + ".json")
        if ref["artifact"] != rel.as_posix():
            raise ValueError("Artifact address mismatch")
        raw = checked_file(archive, rel)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Artifact hash mismatch")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("Invalid artifact")
        check_content(obj)
        objects[digest] = raw
        links.append({"label": label, "kind": kind, "sha256": digest, "source": source,
                      "href": f"/api/levels/{level}/artifacts/{digest}"})
        return obj

    manifest = object_record(pointer["manifest"], "workflow.source_manifest", "development", "Source manifest")
    if manifest != {key: value for key, value in pointer.items() if key != "manifest"}:
        raise ValueError("Manifest pointer mismatch")
    workflow = object_record(pointer["workflow"], "workflow.source", "development", "Package file digests")
    package = workflow["directory"]
    if (not PACKAGE.fullmatch(package) or workflow["display_name"] != f"Level {level}"
            or workflow["git_revision"] != pointer["git_revision"]
            or workflow["contents_sha256"] != pointer["inputs"]["package_sha256"]):
        raise ValueError("Workflow evidence does not match manifest")
    spec = object_record(pointer["spec"], "experiment.spec", "protocol", "Extracted specification")
    if (spec.get("experiment_id") != f"level-{level}" or pointer["spec"]["sha256"] != pointer["inputs"]["spec_sha256"]
            or hashlib.sha256(spec["protocol_text"].encode()).hexdigest() != pointer["protocol"]["sha256"]):
        raise ValueError("Specification does not match protocol")
    for ref in pointer["local_validation"]:
        validation = object_record(ref, "pytest.junit", "local_mock", "Local pytest JUnit")
        counts = validation["counts"]
        if (validation["format"] != "pytest_junit_xml" or validation["source"] != "local_mock"
                or any(type(counts.get(k)) is not int or counts[k] < 0 for k in ("passed", "failed", "error", "skipped"))):
            raise ValueError("Invalid local validation record")
        links[-1]["counts"] = {key: counts[key] for key in ("passed", "failed", "error", "skipped")}
    def optional_pointer(filename):
        try:
            return json.loads(checked_file(archive, Path(f"level-{level}", filename)))
        except FileNotFoundError:
            return None

    review = optional_pointer("plan.json")
    if review is not None:
        expected = {"plan": "Installed-package review plan", "reviewed.checkpoint": "Reviewed workflow checkpoints",
                    "package.review": "Package review outcome"}
        if (review["origin"] != "reviewed_installed_package" or review["schema_version"] != "1"
                or {r["kind"] for r in review["artifacts"]} != set(expected)):
            raise ValueError("Invalid reviewed-plan pointer")
        for ref in review["artifacts"]:
            kind = ref["kind"]
            data = object_record(ref, kind, "development", expected[kind])
            if (ref["run_id"] != f"level-{level}-plan" or data["plan_version"] != review["plan_version"]
                    or (kind == "plan" and data["experiment_id"] != f"level-{level}")):
                raise ValueError("Review does not match the installed package")
            links[-1]["group"] = "review"
            if kind == "package.review":
                links[-1]["outcome"] = data["status"]

    for filename, kind, title in (("operator-inputs.json", "operator.inputs", "Accepted operator inputs"),
                                  ("verification.json", "scientific.verification", "Independent numerical verification")):
        ref = optional_pointer(filename)
        if ref is None:
            continue
        run_id = ref["run_id"]
        if not isinstance(run_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", run_id):
            raise ValueError("Invalid platform run ID")
        capture = json.loads(checked_file(root, Path("evidence/platform", f"level-{level}", run_id + ".json")))
        if (capture["level"], capture["platform_run_id"], capture["source"]) != (level, run_id, "platform"):
            raise ValueError("Archive pointer does not match a platform capture")
        data = object_record(ref, kind, "platform", title)
        links[-1].update(group="controller", run_id=run_id)
        if kind == "operator.inputs":
            rows = {row["form_id"]: row for row in capture["timeline"] if row["kind"] == "operator_answer_accepted"}
            if data["device_set"] != capture["device_set"] or any(
                answer["form_id"] not in rows or any(answer[k] != rows[answer["form_id"]][k] for k in ("answers", "submitted_at"))
                for answer in data["accepted"]
            ):
                raise ValueError("Operator evidence does not match the capture")
            links[-1]["outcome"] = f'{len(data["accepted"])} accepted'
        elif (data["level"], data["platform_run_id"], data["source"]) == (level, run_id, "platform"):
            links[-1]["outcome"] = data["scientific_verdict"]
        else:
            raise ValueError("Independent verification is for a different capture")
    return {"revision": pointer["git_revision"], "package": package, "objects": links}, objects


def catalog_artifacts(root: Path, level: int):
    try:
        index, _ = published_artifacts(root, level)
        return index, False
    except FileNotFoundError:
        return None, (root / "evidence/development" / f"level-{level}/artifacts.json").exists()
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return None, True
