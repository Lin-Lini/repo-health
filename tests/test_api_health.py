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
