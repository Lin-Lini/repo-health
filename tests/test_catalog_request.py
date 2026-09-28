from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.catalog_request import CatalogRequestError, parse_ref, request_public_repository
from repohealth.db import models as m


def _session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    return Session(engine)


def _setup(monkeypatch, *, visibility="public", branches=1):
    monkeypatch.setattr("repohealth.catalog_request.get_settings", lambda: SimpleNamespace(
        session_secret="test-secret", sc_api_base="https://example.invalid", sc_rate_limit_rps=1,
        max_pending_default=4, max_pending_heavy=2))
    monkeypatch.setattr("repohealth.catalog_request.sourcecraft_service_token", lambda **_kwargs: "test-token")

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def repo(self, org, slug):
            assert (org, slug) == ("org", "repo")
            return {"id": "repo-id", "organization": {"slug": org}, "slug": slug,
                    "visibility": visibility, "counters": {"branches": branches}, "is_empty": False}

    monkeypatch.setattr("repohealth.catalog_request.SourceCraftClient", Client)


def test_public_request_indexes_and_enqueues_once(monkeypatch):
    session = _session()
    _setup(monkeypatch)
    sent = []
    monkeypatch.setattr("repohealth.worker.tasks.analyze_repo.send", lambda *args: sent.append(args))

    first = request_public_repository(session, "https://sourcecraft.dev/org/repo", "127.0.0.1")
    second = request_public_repository(session, "org/repo", "127.0.0.1")

    assert first["status"] == "queued"
    assert second["status"] == "already_indexed"
    assert sent == [("org", "repo", "screening")]
    assert session.get(m.Repository, "repo-id").is_active is True
    assert session.get(m.CatalogPin, "repo-id") is not None
    assert session.query(m.CatalogRequest).count() == 1


def test_private_repo_is_never_added_to_public_catalog(monkeypatch):
    session = _session()
    _setup(monkeypatch, visibility="private")

    with pytest.raises(CatalogRequestError) as error:
        request_public_repository(session, "org/repo", "127.0.0.1")

    assert error.value.status == 404
    assert session.query(m.Repository).count() == 0


def test_request_without_service_token_stops_before_sourcecraft(monkeypatch):
    session = _session()
    _setup(monkeypatch)
    monkeypatch.setattr("repohealth.catalog_request.sourcecraft_service_token", lambda **_kwargs: "")

    with pytest.raises(CatalogRequestError) as error:
        request_public_repository(session, "org/repo", "127.0.0.1")

    assert error.value.status == 503
    assert session.query(m.CatalogRequest).count() == 0


def test_public_request_is_limited_per_actor(monkeypatch):
    session = _session()
    _setup(monkeypatch, visibility="private")
    for _ in range(5):
        with pytest.raises(CatalogRequestError) as error:
            request_public_repository(session, "org/repo", "127.0.0.1")
        assert error.value.status == 404

    with pytest.raises(CatalogRequestError) as error:
        request_public_repository(session, "org/repo", "127.0.0.1")
    assert error.value.status == 429
    assert session.query(m.CatalogRequest).count() == 5


@pytest.mark.parametrize("ref", ["https://evil.example/org/repo", "https://sourcecraft.dev/org/repo?token=x",
                                    "org/repo/extra", "org/..", "https://sourcecraft.dev@evil.example/org/repo",
                                    "https://sourcecraft.dev:broken/org/repo"])
def test_invalid_reference_is_rejected(ref):
    with pytest.raises(CatalogRequestError):
        parse_ref(ref)
