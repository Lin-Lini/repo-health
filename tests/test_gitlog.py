import subprocess
from pathlib import Path

from repohealth.sourcecraft import git as gitmod


def _git(repo: Path, *args: str, env: dict | None = None) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def test_iter_commits_parses_numstat(tmp_path: Path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    (repo / "a.py").write_text("print(1)\n# TODO: fix\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "first")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "empty one")
    commits = list(gitmod.iter_commits(repo))
    assert len(commits) == 2
    first = [c for c in commits if c.subject == "first"][0]
    empty = [c for c in commits if c.subject == "empty one"][0]
    assert first.files_changed == 1 and first.additions == 2
    assert empty.files_changed == 0
    assert not first.is_bot and first.author_key == "dev@example.com"
    files = list(gitmod.iter_archive(repo))
    assert files and files[0].path == "a.py" and b"TODO" in files[0].data


def test_clone_bare_keeps_token_out_of_process_args(monkeypatch, tmp_path: Path):
    token = "sc_secret_token"
    calls = []

    def fake_run(args, cwd=None, timeout=600, env=None):
        calls.append({"args": args, "cwd": cwd, "timeout": timeout, "env": env})
        if args[:2] == ["git", "clone"]:
            assert Path(env["GIT_ASKPASS"]).exists()
        if args == ["git", "rev-parse", "HEAD"]:
            return "abc123\n"
        return ""

    monkeypatch.setattr(gitmod, "_run", fake_run)

    result = gitmod.clone_bare("org/name", "repo:demo", "main", token, tmp_path, retries=1)

    clone = calls[0]
    assert token not in " ".join(clone["args"])
    assert clone["env"]["SOURCECRAFT_GIT_TOKEN"] == token
    assert not Path(clone["env"]["GIT_ASKPASS"]).is_relative_to(result.path)
    assert not Path(clone["env"]["GIT_ASKPASS"]).exists()
    assert result.path.name.startswith("repo__")
    gitmod.cleanup(result.path)
