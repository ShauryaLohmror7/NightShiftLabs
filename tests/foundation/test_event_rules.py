from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def event_section(data):
    start = data.index(b"## Event Rules (The Next Experiment Hackathon)")
    stop = data.index(b"\n## ", start + 1)
    return data[start:stop + 1]


def test_protected_bytes():
    for path in ("AGENTS.md", "shared/src/shared/devices.py", "scripts/deploy.py"):
        published = subprocess.check_output(["git", "show", f"event-v1:{path}"], cwd=ROOT)
        current = (ROOT / path).read_bytes()
        if path == "AGENTS.md":
            current, published = event_section(current), event_section(published)
        assert current == published, path


def test_assignments_are_complete_and_disjoint():
    import json
    from itertools import combinations

    owners = json.loads((ROOT / ".brain/owners.json").read_text())
    assert set(owners) == {f"{side}{n:02}" for side in "AB" for n in range(1, 16)}
    for (a, paths), (b, others) in combinations(owners.items(), 2):
        for p in map(Path, paths):
            for q in map(Path, others):
                assert not (p.is_relative_to(q) or q.is_relative_to(p)), (a, b, p, q)
