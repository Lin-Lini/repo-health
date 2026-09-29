"""Public data must disappear when its SourceCraft visibility is revoked."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.public_visibility import public_scope, verify_public_repo
from repohealth.sourcecraft.client import ApiError


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def _repo(session: Session, seen_at: datetime | None = None) -> m.Repository:
    repo = m.Repository(id="r", org_slug="org", slug="repo", web_url="https://sourcecraft.dev/org/repo",
                        visibility="public", is_active=True, current_total=90,
                        seen_at=seen_at or datetime.now(UTC))
    session.add(repo)
    session.commit()
    return repo


def test_expired_catalog_confirmation_is_not_published_with_service_pat(session, monkeypatch):
    _repo(session, datetime.now(UTC) - timedelta(hours=13))
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "service-token")
    assert session.scalar(select(func.count()).select_from(m.Repository).where(*public_scope(session))) == 0
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "")
    assert session.scalar(select(func.count()).select_from(m.Repository).where(*public_scope(session))) == 1


def test_nonlocal_service_without_pat_fails_closed(session, monkeypatch):
    repo = _repo(session)
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "")
    monkeypatch.setattr("repohealth.public_visibility.get_settings", lambda: SimpleNamespace(
        public_base_url="https://repo-health.example.com"))
    assert session.scalar(select(func.count()).select_from(m.Repository).where(*public_scope(session))) == 0
    with pytest.raises(HTTPException) as exc:
        verify_public_repo(session, repo)
    assert exc.value.status_code == 503


@pytest.mark.parametrize("result", [
    {"id": "r", "visibility": "private"},
    {"id": "another", "visibility": "public"},
    ApiError(404),
])
def test_live_revocation_removes_public_score(session, monkeypatch, result):
    repo = _repo(session)
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "service-token")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def repo(self, org, slug):
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr("repohealth.public_visibility.SourceCraftClient", Client)
    with pytest.raises(HTTPException) as exc:
        verify_public_repo(session, repo)
    assert exc.value.status_code == 404
    session.refresh(repo)
    assert repo.visibility == "private" and not repo.is_active
    assert repo.current_total is None


def test_sourcecraft_outage_never_discloses_detail_or_downgrades_visibility(session, monkeypatch):
    repo = _repo(session)
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "service-token")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def repo(self, org, slug):
            raise ApiError(503)

    monkeypatch.setattr("repohealth.public_visibility.SourceCraftClient", Client)
    with pytest.raises(HTTPException) as exc:
        verify_public_repo(session, repo)
    assert exc.value.status_code == 503
    session.refresh(repo)
    assert repo.is_active and repo.current_total == 90


@pytest.mark.parametrize("org_visibility,project_visibility,expected", [
    ("public", "public", None),
    ("private", "public", 404),
    ("public", "internal", 404),
])
def test_public_repo_requires_public_parent_organization_and_project(
    session, monkeypatch, org_visibility, project_visibility, expected,
):
    repo = _repo(session)
    monkeypatch.setattr("repohealth.public_visibility.sourcecraft_service_token", lambda **kwargs: "service-token")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def repo(self, org, slug):
            return {"id": "r", "visibility": "public", "project": {"slug": "sample"}}

        def organization(self, org):
            return {"visibility": org_visibility}

        def project(self, org, slug):
            return {"visibility": project_visibility}

    monkeypatch.setattr("repohealth.public_visibility.SourceCraftClient", Client)
    if expected is None:
        verify_public_repo(session, repo)
        assert repo.is_active and repo.current_total == 90
    else:
        with pytest.raises(HTTPException) as exc:
            verify_public_repo(session, repo)
        assert exc.value.status_code == expected
        session.refresh(repo)
        assert not repo.is_active and repo.current_total is None
