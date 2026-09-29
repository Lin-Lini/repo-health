"""Доступ к приватным репозиториям: результаты видит только тот, кто их анализировал (ТЗ, раздел 9)."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from repohealth.api.auth import visibility_guard
from repohealth.security_import import parse_sarif, parse_upload


class FakeSession:
    def __init__(self, user=None, owned=None):
        self._user, self._owned = user, owned

    def get(self, _model, ident):
        return self._user if ident else None

    def scalar(self, _stmt):
        return self._owned


def request_with(user_id=None):
    return SimpleNamespace(session={"user_id": user_id} if user_id else {})


PUBLIC = SimpleNamespace(id="r1", visibility="public", is_active=True)
STALE_PUBLIC = SimpleNamespace(id="r4", visibility="public", is_active=False)
PRIVATE = SimpleNamespace(id="r2", visibility="private", is_active=False)
INTERNAL = SimpleNamespace(id="r3", visibility="internal", is_active=False)


def test_public_repo_is_open_to_anyone():
    visibility_guard(request_with(), FakeSession(), PUBLIC)


@pytest.mark.parametrize("repo", [STALE_PUBLIC, PRIVATE, INTERNAL])
def test_private_repo_hidden_from_anonymous(repo):
    with pytest.raises(HTTPException) as exc:
        visibility_guard(request_with(), FakeSession(), repo)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("repo", [PRIVATE, INTERNAL])
def test_private_repo_hidden_from_other_user(repo):
    session = FakeSession(user=SimpleNamespace(id="u2"), owned=None)
    with pytest.raises(HTTPException) as exc:
        visibility_guard(request_with("u2"), session, repo)
    assert exc.value.status_code == 404


def test_private_repo_visible_to_owner(monkeypatch):
    monkeypatch.setattr("repohealth.api.auth._current_sourcecraft_access", lambda session, user, repo: True)
    session = FakeSession(user=SimpleNamespace(id="u1"), owned=SimpleNamespace(run_id="run1"))
    visibility_guard(request_with("u1"), session, PRIVATE)


def test_newly_private_repo_falls_back_to_current_personal_access(monkeypatch):
    repo = SimpleNamespace(id="r", visibility="public", is_active=True)

    def revoked(_session, current):
        current.visibility = "private"
        current.is_active = False
        raise HTTPException(404)

    monkeypatch.setattr("repohealth.public_visibility.verify_public_repo", revoked)
    monkeypatch.setattr("repohealth.api.auth._current_sourcecraft_access", lambda session, user, repo: True)
    session = FakeSession(user=SimpleNamespace(id="u1"), owned=SimpleNamespace(run_id="run1"))
    visibility_guard(request_with("u1"), session, repo)


def test_private_repo_hidden_after_access_revoked(monkeypatch):
    monkeypatch.setattr("repohealth.api.auth._current_sourcecraft_access", lambda session, user, repo: False)
    session = FakeSession(user=SimpleNamespace(id="u1"), owned=SimpleNamespace(run_id="run1"))
    with pytest.raises(HTTPException) as exc:
        visibility_guard(request_with("u1"), session, PRIVATE)
    assert exc.value.status_code == 404


def test_sarif_import_maps_severity_and_kind():
    doc = {
        "runs": [{
            "tool": {"driver": {"name": "OpenGrep", "rules": [
                {"id": "sqli", "properties": {"security-severity": "9.5"}},
                {"id": "leaked-token", "properties": {"tags": ["secret"]}},
            ]}},
            "results": [
                {"ruleId": "sqli", "level": "error", "message": {"text": "x"},
                 "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.py"}, "region": {"startLine": 7}}}]},
                {"ruleId": "leaked-token", "level": "warning", "message": {"text": "y"}},
                {"ruleId": "sqli", "level": "error", "message": {"text": "z"}, "baselineState": "fixed"},
            ],
        }]
    }
    parsed = parse_sarif(doc)
    assert parsed["counts"] == {"critical": 1, "medium": 1}
    assert [f["kind"] for f in parsed["findings"]] == ["sast", "secret", "sast"]
    assert parsed["findings"][0]["location"] == "a.py:7"
    assert parsed["findings"][2]["status"] == "resolved"
    assert parsed["last_scan_at"] is None


def test_upload_rejects_foreign_format():
    with pytest.raises(ValueError, match="SARIF"):
        parse_upload("data.json", b'{"hello": "world"}')
