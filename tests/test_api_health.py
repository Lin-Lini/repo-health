from fastapi.testclient import TestClient

from repohealth.api import main


class FakeSession:
    def execute(self, _stmt):
        return None


def test_health_and_healthz_share_contract():
    main.app.dependency_overrides[main.db] = lambda: FakeSession()
    try:
        client = TestClient(main.app)
        for path in ("/health", "/healthz"):
            body = client.get(path).json()
            assert body["status"] == "ok"
            assert body["version"]
            assert body["time"]
    finally:
        main.app.dependency_overrides.clear()


def test_readiness_uses_redacted_doctor(monkeypatch):
    from repohealth import doctor

    monkeypatch.setattr(doctor, "run_doctor", lambda production=False, network=False: {
        "status": "ready",
        "mode": "production" if production else "development",
        "checks": [{"id": "sourcecraft_pat", "status": "ok", "message": "задан"}],
        "summary": {"ok": 1, "warn": 0, "fail": 0},
    })

    body = TestClient(main.app).get("/api/v1/readiness?production=true").json()

    assert body["status"] == "ready"
    assert body["mode"] == "production"
    assert "secret-token-value" not in str(body)
