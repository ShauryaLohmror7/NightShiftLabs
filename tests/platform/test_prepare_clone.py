"""Use independent Git repositories under pytest's temporary directory."""


import pytest

from prepare_clone import git, prepare


@pytest.fixture
def source(tmp_path):
    repo = tmp_path / "team"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Local QA")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "commit.gpgSign", "false")

    def commit(file, body):
        path = repo / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        git(repo, "add", "--", file)
        git(repo, "commit", "-qm", "test fixture")

    commit("w01-hello-world/pyproject.toml", "# starter")
    git(repo, "tag", "event-v1")
    commit("nightshift/agent.py", "# reviewed system")
    commit("w03-unrelated/workflow.py", "# prior workflow")
    commit("timed-runs/level-3/transcript.md", "old fixture")
    return repo, commit


def test_fresh_clone_contains_committed_system_only(source, tmp_path):
    repo, _ = source
    (repo / "nightshift/agent.py").write_text("# dirty system")
    (repo / "nightshift/local-cache").write_text("untracked")
    dest = tmp_path / "new"
    base, revision = prepare(repo, "HEAD", repo.as_uri(), dest)
    assert git(dest, "rev-parse", "HEAD").decode().strip() == base != revision
    assert (dest / "nightshift/agent.py").read_text() == "# reviewed system"
    assert git(dest, "diff", "--cached", "--name-only") == b"nightshift/agent.py\n"
    assert not (dest / "w03-unrelated").exists()
    assert not (dest / "timed-runs").exists()
    assert not (dest / "nightshift/local-cache").exists()
    assert (dest / "w01-hello-world/pyproject.toml").is_file()
    with pytest.raises(ValueError, match="new destination"):
        prepare(repo, "HEAD", repo.as_uri(), dest)


@pytest.mark.parametrize("file", ["shared/src/shared/devices.py", "scripts/deploy.py", "web/.env.local",
                                  "nightshift/examples/w04-example/solution.py"])
def test_protected_or_excluded_export_fails(source, tmp_path, file):
    repo, commit = source
    commit(file, "# synthetic invalid export")
    with pytest.raises(ValueError):
        prepare(repo, "HEAD", repo.as_uri(), tmp_path / "new")
    assert not (tmp_path / "new").exists()
