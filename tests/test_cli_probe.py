from types import SimpleNamespace

import pytest

from repohealth.sourcecraft import cli_probe


def test_cli_probe_checks_identity_and_repository_without_exposing_output(monkeypatch):
    calls = []
    monkeypatch.setattr(cli_probe.shutil, "which", lambda _: "/usr/bin/src")

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="secret", stderr="secret")

    monkeypatch.setattr(cli_probe.subprocess, "run", fake_run)
    assert cli_probe.probe_cli("example/demo") == {
        "status": "ok", "repo": "example/demo", "checks": ["user", "repository"],
    }
    assert calls == [
        ["src", "api", "user", "--silent"],
        ["src", "api", "repos/example/demo", "--silent"],
    ]


def test_cli_probe_reports_missing_cli_and_rejects_bad_repo(monkeypatch):
    monkeypatch.setattr(cli_probe.shutil, "which", lambda _: None)
    assert cli_probe.probe_cli("example/demo")["reason"] == "SourceCraft CLI не установлен"
    with pytest.raises(ValueError):
        cli_probe.probe_cli("example/demo/extra")


def test_cli_probe_does_not_include_cli_error_output(monkeypatch):
    monkeypatch.setattr(cli_probe.shutil, "which", lambda _: "/usr/bin/src")
    monkeypatch.setattr(cli_probe.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=1, stdout="sensitive body", stderr="sensitive header",
    ))
    result = cli_probe.probe_cli("example/demo")
    assert result["status"] == "fail"
    assert "sensitive" not in str(result)
