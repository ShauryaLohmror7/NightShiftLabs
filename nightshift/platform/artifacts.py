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
    return {"revision": pointer["git_revision"], "package": package, "objects": links}, objects


def catalog_artifacts(root: Path, level: int):
    try:
        index, _ = published_artifacts(root, level)
        return index, False
    except FileNotFoundError:
        return None, (root / "evidence/development" / f"level-{level}/artifacts.json").exists()
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return None, True
