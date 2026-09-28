"""Интеграционные проверки кабинета: сессия, подключение токена, изоляция приватных результатов.

Требуют поднятой базы (`make up && make db-init`); без неё тесты пропускаются.
"""
from __future__ import annotations

import base64
import json
import uuid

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


def test_oauth_config_can_be_bootstrapped_from_service(client):
    from repohealth.api.security import decrypt_token
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    if get_settings().yandex_oauth_client_id or get_settings().yandex_oauth_client_secret or get_settings().sourcecraft_pat:
        pytest.skip("сервисные настройки заданы окружением")

    keys = ("yandex_oauth_client_id", "yandex_oauth_client_secret", "sourcecraft_pat")
    with session_scope() as s:
        m.Base.metadata.create_all(bind=s.get_bind(), tables=[m.RuntimeSetting.__table__])
        for key in keys:
            row = s.get(m.RuntimeSetting, key)
            if row:
                s.delete(row)

    try:
        before = client.get("/api/v1/auth/config").json()
        assert before["oauth_configured"] is False
        assert before["sourcecraft_configured"] is False
        assert before["source"] == "missing"
        assert before["redirect_uri"].endswith("/auth/yandex/callback")

        res = client.post("/api/v1/auth/config", json={
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
            "sourcecraft_pat": "test-sourcecraft-token",
        })
        assert res.status_code == 200
        assert res.json()["oauth_configured"] is True
        assert res.json()["sourcecraft_configured"] is True

        after = client.get("/api/v1/auth/config").json()
        assert after["oauth_configured"] is True
        assert after["sourcecraft_configured"] is True
        assert after["source"] == "service"

        with session_scope() as s:
            secret = s.get(m.RuntimeSetting, "yandex_oauth_client_secret")
            assert secret is not None
            assert secret.encrypted is True
            assert "test-client-secret" not in secret.value
            assert decrypt_token(secret.value) == "test-client-secret"
            pat = s.get(m.RuntimeSetting, "sourcecraft_pat")
            assert pat is not None
            assert pat.encrypted is True
            assert "test-sourcecraft-token" not in pat.value
            assert decrypt_token(pat.value) == "test-sourcecraft-token"

        duplicate = client.post("/api/v1/auth/config", json={
            "client_id": "another-client-id",
            "client_secret": "another-secret",
        })
        assert duplicate.status_code == 409
    finally:
        with session_scope() as s:
            for key in keys:
                row = s.get(m.RuntimeSetting, key)
                if row:
                    s.delete(row)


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
