from pathlib import Path

from repohealth.collectors.base import Context
from repohealth.collectors.files import _dependency_files, _parse_ci_config, _readme_features, collect_files
from repohealth.config import Settings
from repohealth.methodology.metrics import compute_raw
from repohealth.snapshot.models import RepoMeta, Snapshot, SourceStatus
from tests.scenarios.factory import NOW


def test_readme_sections_detected():
    text = "# Proj\n\n## Installation\npip install x\n\n## Usage\n```bash\npython main.py\n```\n## License\nMIT"
    f = _readme_features(text)
    assert {"install", "run", "license", "description"} <= set(f.sections)
    assert f.has_code_blocks and f.headings == 4


def test_ci_config_parsed():
    cfg = _parse_ci_config("on:\n  push: build\n  pull_request: build\nworkflows:\n  build:\n    tasks: [{name: test, cubes: [{script: [pytest]}]}]\n")
    assert cfg["workflows"] == ["build"] and set(cfg["triggers"]) == {"push", "pull_request"}


def test_lockfile_must_cover_each_subproject():
    paths = {"pyproject.toml", "web/package.json", "web/package-lock.json", "tests/fixtures/package.json"}
    manifests, locks, required, unlocked = _dependency_files(paths)
    assert manifests == ["pyproject.toml", "web/package.json"]
    assert locks == ["web/package-lock.json"]
    assert required == manifests
    assert unlocked == ["pyproject.toml"]
    assert _dependency_files(paths | {"requirements.lock"})[3] == []


def test_monorepo_tooling_is_detected_without_duplicate_configs(monkeypatch):
    from repohealth.sourcecraft import git as gitmod

    paths = {"README.md", "pyproject.toml", "requirements.lock", "web/package.json", "web/package-lock.json", "web/eslint.config.mjs", ".editorconfig"}
    content = {
        "README.md": b"# Project\n## Installation and run\n## Usage\n## Build\n## Tests\n## License\n",
        "pyproject.toml": b"[tool.ruff]\nline-length = 150\n",
    }
    monkeypatch.setattr(gitmod, "show_file", lambda _repo, path: content.get(path, b""))
    monkeypatch.setattr(gitmod, "list_files", lambda _repo: sorted(paths))
    ctx = Context(client=None, settings=Settings(_env_file=None), meta=RepoMeta(id="r", org="o", slug="r", web_url="https://sourcecraft.dev/o/r"), clone_path=Path("/unused"), extra={"tree_paths": paths})
    result = collect_files(ctx)
    assert result.data.unlocked_manifests == []
    assert result.data.linters == ["eslint", "ruff"]
    assert result.data.editorconfig is True
    assert {"install", "run", "usage", "build", "test", "license"} <= set(result.data.readme.sections)


def test_unreadable_readme_does_not_look_like_empty_readme(monkeypatch):
    from repohealth.sourcecraft import git as gitmod

    monkeypatch.setattr(gitmod, "show_file", lambda _repo, _path: None)
    monkeypatch.setattr(gitmod, "list_files", lambda _repo: ["README.md"])
    meta = RepoMeta(id="r", org="o", slug="r", web_url="https://sourcecraft.dev/o/r")
    ctx = Context(client=None, settings=Settings(_env_file=None), meta=meta, clone_path=Path("/unused"))
    result = collect_files(ctx)
    assert result.status == SourceStatus.PARTIAL
    assert result.data.readme.present and not result.data.readme_readable
    snap = Snapshot(collected_at=NOW, meta=meta, coverage={"files": result.coverage()}, files=result.data)
    raw, _ = compute_raw(snap, now=NOW)
    assert raw["docs.readme_quality"] is None
    assert raw["docs.readme_length"] is None


def test_missing_tree_is_not_reported_as_empty_repository():
    meta = RepoMeta(id="r", org="o", slug="r", web_url="https://sourcecraft.dev/o/r", head_sha="abc")
    ctx = Context(client=None, settings=Settings(_env_file=None), meta=meta,
                  extra={"tree_status": SourceStatus.UNAVAILABLE})
    result = collect_files(ctx)
    assert result.status == SourceStatus.UNAVAILABLE
