from types import SimpleNamespace

from fastapi.testclient import TestClient

from repohealth.doctor import format_doctor, run_doctor
from repohealth.runtime_settings import sourcecraft_service_token


def settings(**overrides):
    base = dict(
        sourcecraft_api_token="",
        sourcecraft_pat="pat",
        session_secret="session",
        token_encryption_key="token-key",
        public_base_url="https://repo-health.example.com",
        api_base_url="https://repo-health.example.com",
        yandex_oauth_client_id="client",
        yandex_oauth_client_secret="secret",
        workdir="/tmp/repohealth-doctor-test",
        redis_url="redis://localhost:6379/0",
        sc_api_base="https://api.sourcecraft.tech",
        sc_rate_limit_rps=8,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_doctor_reports_ready_without_external_services():
    result = run_doctor(settings=settings(), include_db=False, include_redis=False)

    assert result["status"] in {"ready", "degraded"}
    assert not any(c["status"] == "fail" for c in result["checks"])
    assert any(c["id"] == "methodology" and c["status"] == "ok" for c in result["checks"])


def test_doctor_production_rejects_localhost_and_generated_secrets():
    result = run_doctor(
        production=True,
        settings=settings(session_secret="", token_encryption_key="", public_base_url="http://localhost:3000"),
        include_db=False,
        include_redis=False,
    )

    failed = {c["id"] for c in result["checks"] if c["status"] == "fail"}
    assert {"session_secret", "token_encryption_key", "public_base_url"}.issubset(failed)
    assert result["status"] == "fail"


def test_production_readiness_requires_server_api_credential_and_oauth():
    result = run_doctor(
        production=True,
        settings=settings(sourcecraft_pat="", yandex_oauth_client_id="", yandex_oauth_client_secret=""),
        include_db=False,
        include_redis=False,
    )
    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert {"sourcecraft_pat", "yandex_oauth"}.issubset(failed)
    assert result["status"] == "fail"


def test_production_readiness_accepts_non_pat_bearer_token():
    result = run_doctor(
        production=True,
        settings=settings(sourcecraft_api_token="iam-token", sourcecraft_pat=""),
        include_db=False,
        include_redis=False,
    )
    check = next(check for check in result["checks"] if check["id"] == "sourcecraft_pat")
    assert check["status"] == "ok"
    assert sourcecraft_service_token(settings=settings(sourcecraft_api_token="iam-token")) == "iam-token"


def test_network_doctor_checks_catalog_scope_not_only_authentication(monkeypatch):
    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def public_repo_page(self, page_size):
            assert page_size == 1
            raise PermissionError("catalog scope denied")

    monkeypatch.setattr("repohealth.sourcecraft.client.SourceCraftClient", Client)
    result = run_doctor(network=True, settings=settings(), include_db=False, include_redis=False)
    check = next(check for check in result["checks"] if check["id"] == "sourcecraft_api")
    assert check["status"] == "fail"
    assert "catalog scope denied" in check["message"]


def test_network_doctor_accepts_readable_catalog(monkeypatch):
    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def public_repo_page(self, page_size):
            assert page_size == 1
            return [{"id": "public"}], "next-page"

    monkeypatch.setattr("repohealth.sourcecraft.client.SourceCraftClient", Client)
    result = run_doctor(network=True, settings=settings(), include_db=False, include_redis=False)
    check = next(check for check in result["checks"] if check["id"] == "sourcecraft_api")
    assert check["status"] == "ok"
    assert "каталога" in check["message"]


def test_format_doctor_is_human_readable():
    text = format_doctor({"status": "ready", "mode": "development", "checks": [
        {"title": "Методика", "status": "ok", "message": "v1.1", "action": ""},
    ]})

    assert "Repo Health doctor: ready" in text
    assert "[OK  ] Методика: v1.1" in text


def test_readiness_returns_unavailable_when_checks_fail(monkeypatch):
    from repohealth.api.main import app

    monkeypatch.setattr("repohealth.doctor.run_doctor", lambda **kwargs: {"status": "fail", "checks": []})
    response = TestClient(app).get("/api/v1/readiness?production=true")
    assert response.status_code == 503
    assert response.json()["status"] == "fail"
