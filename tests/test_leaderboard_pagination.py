"""The result count must match the list filters used by page navigation."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.api.main import compare, leaderboard, leaderboard_count
from repohealth.db import models as m


def test_leaderboard_count_matches_filtered_pages():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            m.Repository(id="one", org_slug="demo", slug="first", web_url="https://example.invalid/first",
                         visibility="public", is_active=True, language="Python", current_total=82),
            m.Repository(id="two", org_slug="demo", slug="second", web_url="https://example.invalid/second",
                         visibility="public", is_active=True, language="Python", current_total=60),
            m.Repository(id="three", org_slug="demo", slug="unscored", web_url="https://example.invalid/unscored",
                         visibility="public", is_active=True, language="Go"),
            m.Repository(id="hidden", org_slug="demo", slug="private", web_url="https://example.invalid/private",
                         visibility="private", is_active=False, language="Python", current_total=90),
        ])
        session.commit()

        filters = dict(language="Python", include_unscored=False, min_confidence=0.0,
                       with_ci=None, security_status=None, q="demo/")
        assert leaderboard_count(session, **filters) == {"total": 2}
        first = leaderboard(session, **filters, sort="score", page=1, page_size=1)
        second = leaderboard(session, **filters, sort="score", page=2, page_size=1)
        assert [repo.slug for repo in first + second] == ["first", "second"]
        assert leaderboard(session, **filters, sort="score", page=3, page_size=1) == []

        filters.update(language=None, include_unscored=True)
        assert leaderboard_count(session, **filters) == {"total": 3}
    engine.dispose()


def test_leaderboard_delta_starts_at_current_methodology_version():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with Session(engine) as session:
        repo = m.Repository(id="one", org_slug="demo", slug="first", web_url="https://example.invalid/first",
                            visibility="public", is_active=True, current_total=70, current_score_id="score")
        session.add_all([
            repo,
            m.Snapshot(id="snap", repo_id="one", collected_at=today, content_hash="x", schema_version="1",
                       size_class="small", coverage={"tree": {"status": "ok"}}, data={}),
            m.Score(id="score", repo_id="one", snapshot_id="snap", methodology_version="1.2", total=70,
                    confidence=0.69, coverage_pct=50, categories={"ci": {"status": "ok", "score": 0}},
                    explanation={"raw": {"ci.config_present": False}}),
            m.ScoreHistory(repo_id="one", day=today - timedelta(days=10), total=85, rank=1,
                           categories={}, methodology_version="1.1"),
        ])
        session.commit()
        filters = dict(language=None, include_unscored=False, min_confidence=0.0,
                       with_ci=None, security_status=None, q=None, sort="score", page=1, page_size=50)
        assert leaderboard(session, **filters)[0].score_delta_30d is None
        count_filters = {key: filters[key] for key in (
            "language", "include_unscored", "min_confidence", "security_status", "q")}
        assert leaderboard_count(session, **count_filters, with_ci=True) == {"total": 0}
        assert leaderboard_count(session, **count_filters, with_ci=False) == {"total": 1}
        session.add(m.ScoreHistory(repo_id="one", day=today - timedelta(days=2), total=75, rank=1,
                                   categories={}, methodology_version="1.2"))
        session.commit()
        assert leaderboard(session, **filters)[0].score_delta_30d == -5
    engine.dispose()


@pytest.mark.parametrize("repos", [
    "org/a,org/a",
    "org/a,org/b,org/c,org/d,org/e,org/f",
])
def test_compare_rejects_duplicate_or_more_than_five_repositories(repos):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session, pytest.raises(HTTPException) as exc:
        compare(session, repos=repos)
    assert exc.value.status_code == 400
    engine.dispose()
