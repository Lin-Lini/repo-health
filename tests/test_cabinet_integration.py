"""Интеграционные проверки кабинета: сессия, подключение токена, изоляция приватных результатов.

Требуют поднятой базы (`make up && make db-init`); без неё тесты пропускаются.
"""
from __future__ import annotations

import base64
import json
import uuid
from urllib.parse import parse_qs, urlparse

import itsdangerous
import pytest
from fastapi.testclient import TestClient

from repohealth.config import get_settings


def _db_available() -> bool:
    try:
        from sqlalchemy import select

        from repohealth.db.session import session_scope

        with session_scope() as s:
            s.execute(select(1))
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _db_available(), reason="нужна поднятая база данных")


def session_cookie(data: dict) -> str:
    """Подписывает cookie ровно так же, как SessionMiddleware, чтобы не поднимать OAuth ради теста."""
    signer = itsdangerous.TimestampSigner(get_settings().session_secret)
    payload = base64.b64encode(json.dumps(data).encode())
    return signer.sign(payload).decode()


@pytest.fixture
def client():
    from repohealth.api.main import app

    return TestClient(app)


@pytest.fixture
def user():
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    uid = str(uuid.uuid4())
    with session_scope() as s:
        s.add(m.User(id=uid, yandex_id=f"test-{uid}", login="tester", display_name="Тестовый пользователь"))
    yield uid
    with session_scope() as s:
        s.query(m.UserCredential).filter(m.UserCredential.user_id == uid).delete()
        s.query(m.PrivateAnalysis).filter(m.PrivateAnalysis.user_id == uid).delete()
        s.query(m.User).filter(m.User.id == uid).delete()


def test_anonymous_sees_no_profile(client):
    body = client.get("/api/v1/me").json()
    assert body["authenticated"] is False


def test_service_configuration_is_not_publicly_mutable(client):
    assert client.get("/api/v1/auth/config").status_code == 404
    assert client.post("/api/v1/auth/config", json={"client_id": "example"}).status_code == 404


@pytest.mark.parametrize("avatar_id,is_empty,expected_avatar", [
    ("123456", False, "https://avatars.yandex.net/get-yapic/123456/islands-75"),
    ("123456", True, ""),
    (None, False, ""),
])
def test_yandex_login_callback_and_logout(client, monkeypatch, avatar_id, is_empty, expected_avatar):
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    yandex_id = f"oauth-test-{uuid.uuid4()}"
    monkeypatch.setattr("repohealth.api.auth.oauth_credentials", lambda session=None: ("dev-client-id", "dev-secret", "server"))

    class Response:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class YandexHttp:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, data):
            assert data["client_id"] == "dev-client-id"
            assert data["redirect_uri"].endswith("/auth/yandex/callback")
            return Response({"access_token": "test-access-token"})

        def get(self, url, headers):
            assert headers["Authorization"] == "OAuth test-access-token"
            return Response({"id": yandex_id, "login": "oauth_tester", "display_name": "OAuth Tester",
                             "default_avatar_id": avatar_id, "is_avatar_empty": is_empty})

    monkeypatch.setattr("repohealth.api.auth.httpx.Client", YandexHttp)
    login = client.get("/auth/yandex/login", follow_redirects=False)
    assert login.status_code == 307
    params = parse_qs(urlparse(login.headers["location"]).query)
    assert params["client_id"] == ["dev-client-id"]
    assert client.get("/auth/yandex/callback?code=ok&state=wrong", follow_redirects=False).headers["location"].endswith("error=bad_state")

    callback = client.get(f"/auth/yandex/callback?code=ok&state={params['state'][0]}", follow_redirects=False)
    assert callback.status_code == 307
    assert callback.headers["location"].endswith("/cabinet")
    profile = client.get("/api/v1/me").json()["user"]
    assert profile["login"] == "oauth_tester"
    assert profile["avatar_url"] == expected_avatar
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/me").json()["authenticated"] is False
    with session_scope() as session:
        session.query(m.User).filter(m.User.yandex_id == yandex_id).delete()


def test_session_cookie_authenticates(client, user):
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    body = client.get("/api/v1/me").json()
    assert body["authenticated"] is True
    assert body["user"]["login"] == "tester"
    assert body["token_connected"] is False


def test_repos_require_connected_token(client, user):
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    res = client.get("/api/v1/me/repos")
    assert res.status_code == 400
    assert "токен" in res.json()["detail"]


def test_repos_use_accessible_list_and_preserve_visibility(client, user, monkeypatch):
    from repohealth.api.security import encrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    class AccessibleReposClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def my_repos(self):
            return iter([
                {"id": "public-id", "organization": {"slug": "mine"}, "slug": "public", "visibility": "public"},
                {"id": "private-id", "organization": {"slug": "shared"}, "slug": "private", "visibility": "private"},
            ])

    monkeypatch.setattr("repohealth.api.auth.SourceCraftClient", AccessibleReposClient)
    with session_scope() as session:
        session.add(m.UserCredential(user_id=user, provider="sourcecraft_pat", encrypted_token=encrypt_token("test-pat")))
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    response = client.get("/api/v1/me/repos")
    assert response.status_code == 200
    assert [(repo["full_name"], repo["visibility"]) for repo in response.json()] == [
        ("mine/public", "public"), ("shared/private", "private")
    ]


def test_repo_outside_personal_list_can_be_analyzed_after_direct_access_check(client, user, monkeypatch):
    from repohealth.api.security import encrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope
    from repohealth.sourcecraft.client import ApiError
    from repohealth.worker import tasks

    queued = []

    class DirectAccessClient:
        empty = False
        unavailable = False

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def repo(self, org, slug):
            assert (org, slug) == ("shared", "outside")
            if self.unavailable:
                raise ApiError(503, "unavailable", "temporary failure", "/repos/shared/outside")
            return {"visibility": "private", "is_empty": self.empty}

    class FakeActor:
        def send(self, *args):
            queued.append(args)

    monkeypatch.setattr("repohealth.api.auth.SourceCraftClient", DirectAccessClient)
    monkeypatch.setattr(tasks, "analyze_repo_for_user", FakeActor())
    with session_scope() as session:
        session.add(m.UserCredential(user_id=user, provider="sourcecraft_pat", encrypted_token=encrypt_token("test-pat")))
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))

    response = client.post("/api/v1/me/repos/shared/outside/analyze")
    assert response.status_code == 200
    assert response.json()["repo"] == "shared/outside"
    assert queued[0][:3] == ("shared", "outside", user)

    DirectAccessClient.empty = True
    empty = client.post("/api/v1/me/repos/shared/outside/analyze")
    assert empty.status_code == 400
    assert len(queued) == 1

    DirectAccessClient.empty = False
    DirectAccessClient.unavailable = True
    unavailable = client.post("/api/v1/me/repos/shared/outside/analyze")
    assert unavailable.status_code == 502
    assert len(queued) == 1


def test_sourcecraft_list_failure_has_readable_response(client, user, monkeypatch):
    from repohealth.api.security import encrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope
    from repohealth.sourcecraft.client import ApiError

    class UnavailableReposClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def my_repos(self):
            raise ApiError(500, "unavailable", "remote failure", "/me/repos")

    monkeypatch.setattr("repohealth.api.auth.SourceCraftClient", UnavailableReposClient)
    with session_scope() as session:
        session.add(m.UserCredential(user_id=user, provider="sourcecraft_pat", encrypted_token=encrypt_token("test-pat")))
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    response = client.get("/api/v1/me/repos")
    assert response.status_code == 502
    assert "SourceCraft не вернул список" in response.json()["detail"]


def test_bad_token_is_rejected_by_sourcecraft(client, user):
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    res = client.post("/api/v1/me/token", json={"token": "obviously-not-a-valid-token"})
    assert res.status_code == 400
    assert "SourceCraft" in res.json()["detail"]


def test_token_is_encrypted_at_rest(user):
    from repohealth.api.security import decrypt_token, encrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    secret = "pat-secret-value-123"
    with session_scope() as s:
        s.add(m.UserCredential(user_id=user, provider="sourcecraft_pat", encrypted_token=encrypt_token(secret)))
    with session_scope() as s:
        cred = s.query(m.UserCredential).filter(m.UserCredential.user_id == user).one()
        assert secret not in cred.encrypted_token
        assert decrypt_token(cred.encrypted_token) == secret


def test_user_upload_cannot_change_public_security_score(client, user, monkeypatch):
    from repohealth.api.security import encrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    class PublicRepoClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def repo(self, org, slug):
            return {"id": "public-repo-id", "visibility": "public"}

    monkeypatch.setattr("repohealth.api.auth.SourceCraftClient", PublicRepoClient)
    with session_scope() as s:
        s.add(m.UserCredential(user_id=user, provider="sourcecraft_pat", encrypted_token=encrypt_token("test-pat")))
    client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
    response = client.post("/api/v1/me/repos/org/public/security-upload",
                           files={"file": ("scan.sarif", b'{"runs": []}', "application/json")})
    assert response.status_code == 400
    assert "публичного рейтинга" in response.json()["detail"]


def test_private_repo_is_hidden_from_anonymous_api(client):
    """Приватный репозиторий не отдаётся через публичный API и не попадает в рейтинг."""
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    repo_id = str(uuid.uuid4())
    with session_scope() as s:
        s.add(m.Repository(id=repo_id, org_slug="secret-org", slug="secret-repo",
                           web_url="https://sourcecraft.dev/secret-org/secret-repo", visibility="private",
                           current_total=99.0))
    try:
        assert client.get("/api/v1/repos/secret-org/secret-repo").status_code == 404
        assert client.get("/badge/secret-org/secret-repo.svg").status_code == 200  # бейдж отдаётся, но без данных
        assert "нет данных" in client.get("/badge/secret-org/secret-repo.svg").text
        board = client.get("/api/v1/leaderboard?page_size=200").json()
        assert all(x["slug"] != "secret-repo" for x in board)
    finally:
        with session_scope() as s:
            s.query(m.Repository).filter(m.Repository.id == repo_id).delete()


def test_private_result_and_report_disappear_after_access_revoked(client, user, monkeypatch):
    """HTTP path checks the current SourceCraft permission before returning a stored result."""
    from datetime import UTC, datetime

    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    repo_id = str(uuid.uuid4())
    slug = f"private-test-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    with session_scope() as session:
        session.add(m.Repository(id=repo_id, org_slug="test-org", slug=slug,
                                 web_url=f"https://sourcecraft.dev/test-org/{slug}", visibility="private",
                                 is_active=False))
        session.flush()
        snapshot = m.Snapshot(repo_id=repo_id, collected_at=now, content_hash=repo_id.replace("-", ""),
                              schema_version="1", size_class="small", coverage={}, data={"facts": []})
        session.add(snapshot)
        session.flush()
        score = m.Score(repo_id=repo_id, snapshot_id=snapshot.id, methodology_version="1.1", total=72.0,
                        confidence=0.8, coverage_pct=80.0, categories={}, explanation={"categories": {}},
                        strengths=[], weaknesses=[], flags=[])
        session.add(score)
        session.flush()
        run = m.AnalysisRun(repo_id=repo_id, trigger="user", requested_by=user, status="done", kind="full",
                            started_at=now, finished_at=now, snapshot_id=snapshot.id, score_id=score.id)
        session.add(run)
        session.flush()
        session.add(m.PrivateAnalysis(run_id=run.id, user_id=user, repo_id=repo_id))

    path = f"/api/v1/repos/test-org/{slug}"
    allowed = {"value": True}
    monkeypatch.setattr("repohealth.api.auth._current_sourcecraft_access", lambda *_: allowed["value"])
    try:
        assert client.get(path).status_code == 404
        client.cookies.set("repohealth_session", session_cookie({"user_id": user}))
        visible = client.get(path)
        assert visible.status_code == 200
        assert visible.json()["score"]["total"] == 72.0
        assert client.get(path + "/report.md").status_code == 200
        assert len(client.get("/api/v1/me/analyses").json()) == 1
        assert client.get(f"/api/v1/leaderboard?q={slug}").json() == []

        allowed["value"] = False
        assert client.get(path).status_code == 404
        assert client.get(path + "/report.md").status_code == 404
        assert client.get("/api/v1/me/analyses").json() == []
    finally:
        with session_scope() as session:
            session.query(m.PrivateAnalysis).filter(m.PrivateAnalysis.repo_id == repo_id).delete()
            session.query(m.AnalysisRun).filter(m.AnalysisRun.repo_id == repo_id).delete()
            session.query(m.Score).filter(m.Score.repo_id == repo_id).delete()
            session.query(m.Snapshot).filter(m.Snapshot.repo_id == repo_id).delete()
            session.query(m.Repository).filter(m.Repository.id == repo_id).delete()
