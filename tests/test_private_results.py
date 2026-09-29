"""Private analyses and user uploads must stay out of shared results."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.api.auth import my_analyses
from repohealth.api.main import badge, badge_category, compare
from repohealth.db import models as m
from repohealth.views import build_repo_view, personal_history


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def _score(session: Session, repo: m.Repository, user_id: str | None, total: float, at: datetime) -> str:
    snap = m.Snapshot(repo_id=repo.id, collected_at=at, content_hash=user_id or "shared",
                      schema_version="1", size_class="small", coverage={},
                      data={"facts": [{"key": "owner", "value": user_id or "shared"}]})
    session.add(snap)
    session.flush()
    score = m.Score(repo_id=repo.id, snapshot_id=snap.id, methodology_version="1.1",
                    total=total, confidence=1.0, coverage_pct=100.0, categories={},
                    explanation={"categories": {}}, strengths=[], weaknesses=[], flags=[])
    session.add(score)
    session.flush()
    session.add(m.AnalysisRun(repo_id=repo.id, trigger="user" if user_id else "schedule", requested_by=user_id, kind="full",
                              status="done", created_at=at, started_at=at, finished_at=at,
                              snapshot_id=snap.id, score_id=score.id))
    repo.current_score_id = score.id  # Simulate legacy shared pointer to another user's result.
    repo.current_total = total
    session.commit()
    return score.id


def test_private_view_uses_only_requesters_run(session):
    repo = m.Repository(id="private-id", org_slug="org", slug="private", web_url="https://example.invalid/private",
                        visibility="private", is_active=False)
    session.add(repo)
    session.commit()
    now = datetime.now(UTC)
    _score(session, repo, "alice", 42.0, now - timedelta(days=1))
    _score(session, repo, "bob", 91.0, now)

    alice = build_repo_view(session, "org", "private", user_id="alice")
    bob = build_repo_view(session, "org", "private", user_id="bob")
    assert alice["score"]["total"] == 42.0
    assert alice["snapshot"]["facts"][0]["value"] == "alice"
    assert bob["score"]["total"] == 91.0
    assert len(personal_history(session, repo.id, "alice")) == 1
    assert build_repo_view(session, "org", "private") is None


def test_compare_does_not_expose_private_repository(session):
    session.add_all([
        m.Repository(id="private-id", org_slug="org", slug="private",
                     web_url="https://example.invalid/private", visibility="private"),
        m.Repository(id="public-id", org_slug="org", slug="public",
                     web_url="https://example.invalid/public", visibility="public", is_active=True),
    ])
    session.commit()
    with pytest.raises(HTTPException) as exc:
        compare(session, repos="org/private,org/public")
    assert exc.value.status_code == 404


def test_inactive_public_repository_is_hidden_from_comparison_and_badges(session):
    repo = m.Repository(id="stale-id", org_slug="org", slug="stale",
                        web_url="https://example.invalid/stale", visibility="public", is_active=False,
                        current_total=88.0, current_categories={"security": {"score": 90.0, "status": "ok"}})
    session.add_all([
        repo,
        m.Repository(id="public-id", org_slug="org", slug="public",
                     web_url="https://example.invalid/public", visibility="public", is_active=True),
    ])
    session.commit()
    with pytest.raises(HTTPException) as exc:
        compare(session, repos="org/stale,org/public")
    assert exc.value.status_code == 404
    score_image = badge("org", "stale", session)
    category_image = badge_category("org", "stale", "security", session)
    assert b"88" not in score_image.body
    assert b"90" not in category_image.body
    assert score_image.headers["cache-control"] == "no-store"
    assert category_image.headers["cache-control"] == "no-store"


def test_public_view_keeps_personal_analysis_separate(session):
    repo = m.Repository(id="public-id", org_slug="org", slug="public", web_url="https://example.invalid/public",
                        visibility="public", is_active=True)
    session.add(repo)
    session.commit()
    now = datetime.now(UTC)
    shared_id = _score(session, repo, None, 70.0, now - timedelta(days=1))
    _score(session, repo, "alice", 90.0, now)
    repo.current_score_id = shared_id
    repo.current_total = 70.0
    session.commit()

    shared = build_repo_view(session, "org", "public")
    personal = build_repo_view(session, "org", "public", user_id="alice")
    assert shared["score"]["total"] == 70.0
    assert shared["repository"]["analysis_scope"] == "public"
    assert shared["last_run"]["trigger"] == "schedule"
    assert personal["score"]["total"] == 90.0
    assert personal["repository"]["analysis_scope"] == "personal"
    assert personal["last_run"]["trigger"] == "user"


def test_public_view_does_not_expose_personal_score_from_stale_pointer(session):
    repo = m.Repository(id="public-id", org_slug="org", slug="public", web_url="https://example.invalid/public",
                        visibility="public", is_active=True)
    session.add(repo)
    session.commit()
    now = datetime.now(UTC)
    _score(session, repo, None, 70.0, now - timedelta(days=1))
    _score(session, repo, "alice", 90.0, now)
    public = build_repo_view(session, "org", "public")
    assert public["score"] is None
    assert public["snapshot"] is None
    assert public["change"] is None


def test_my_analyses_uses_personal_score_not_shared_pointer(session):
    user = m.User(id="alice", yandex_id="alice", login="alice")
    repo = m.Repository(id="public-id", org_slug="org", slug="public", web_url="https://example.invalid/public",
                        visibility="public", is_active=True)
    session.add_all([user, repo])
    session.commit()
    now = datetime.now(UTC)
    shared_id = _score(session, repo, None, 70.0, now - timedelta(days=1))
    personal_id = _score(session, repo, "alice", 90.0, now)
    personal_run = session.query(m.AnalysisRun).filter(m.AnalysisRun.score_id == personal_id).one()
    session.add(m.PrivateAnalysis(run_id=personal_run.id, user_id="alice", repo_id=repo.id))
    repo.current_score_id = shared_id
    repo.current_total = 70.0
    session.commit()

    rows = my_analyses(session, user)
    assert len(rows) == 1
    assert rows[0]["total"] == 90.0


def test_my_analyses_hides_private_result_after_access_revoked(session, monkeypatch):
    user = m.User(id="alice", yandex_id="alice", login="alice")
    repo = m.Repository(id="private-id", org_slug="org", slug="private", web_url="https://example.invalid/private",
                        visibility="private", is_active=False)
    session.add_all([user, repo])
    session.commit()
    score_id = _score(session, repo, "alice", 90.0, datetime.now(UTC))
    run = session.query(m.AnalysisRun).filter(m.AnalysisRun.score_id == score_id).one()
    session.add(m.PrivateAnalysis(run_id=run.id, user_id="alice", repo_id=repo.id))
    session.commit()
    monkeypatch.setattr("repohealth.api.auth._current_sourcecraft_access", lambda *_: False)

    assert my_analyses(session, user) == []
