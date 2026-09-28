from types import SimpleNamespace

from repohealth.doctor import format_doctor, run_doctor


def settings(**overrides):
    base = dict(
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


def test_format_doctor_is_human_readable():
    text = format_doctor({"status": "ready", "mode": "development", "checks": [
        {"title": "Методика", "status": "ok", "message": "v1.1", "action": ""},
    ]})

    assert "Repo Health doctor: ready" in text
    assert "[OK  ] Методика: v1.1" in text
