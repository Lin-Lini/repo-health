"""The result count must match the list filters used by page navigation."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.api.main import compare, leaderboard, leaderboard_count
from repohealth.db import models as m
from repohealth.methodology.engine import load_methodology


def seed_scores(session):
    """Give scored catalog fixtures a real current-version score row."""
    session.flush()
    for repo in session.query(m.Repository).all():
        if repo.current_total is None or repo.current_score_id:
            continue
        snapshot = m.Snapshot(repo_id=repo.id, collected_at=datetime.now(UTC), content_hash=repo.id,
                              schema_version="1", size_class="small", coverage={}, data={})
        session.add(snapshot)
        session.flush()
        score = m.Score(repo_id=repo.id, snapshot_id=snapshot.id, total=repo.current_total,
                        confidence=repo.current_confidence or 1, categories={}, explanation={},
                        methodology_version=str(load_methodology()["version"]))
        session.add(score)
        session.flush()
        repo.current_score_id = score.id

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
        seed_scores(session)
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


def test_filtered_leaderboard_preserves_global_place():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            m.Repository(id="a", org_slug="demo", slug="go", web_url="https://example.invalid/go",
                         visibility="public", is_active=True, language="Go", current_total=95),
            m.Repository(id="b", org_slug="demo", slug="python", web_url="https://example.invalid/python",
                         visibility="public", is_active=True, language="Python", current_total=85),
        ])
        seed_scores(session)
        session.commit()
        filtered = leaderboard(session, language="Python", include_unscored=False, min_confidence=0,
                               with_ci=None, security_status=None, q=None, sort="score", page=1, page_size=50)
        assert [(row.slug, row.rank) for row in filtered] == [("python", 2)]
    engine.dispose()


def test_leaderboard_search_treats_like_wildcards_as_literal_name_characters():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            m.Repository(id="underscore", org_slug="demo", slug="my_repo",
                         web_url="https://example.invalid/my_repo", visibility="public", is_active=True,
                         current_total=50),
            m.Repository(id="plain", org_slug="demo", slug="myXrepo",
                         web_url="https://example.invalid/myXrepo", visibility="public", is_active=True,
                         current_total=50),
        ])
        seed_scores(session)
        session.commit()
        filters = dict(language=None, include_unscored=False, min_confidence=0.0,
                       with_ci=None, security_status=None, q="my_repo")
        assert leaderboard_count(session, **filters) == {"total": 1}
        assert [item.id for item in leaderboard(session, **filters, sort="score", page=1, page_size=50)] == ["underscore"]
        assert leaderboard_count(session, **{**filters, "q": "%"}) == {"total": 0}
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
            m.Score(id="score", repo_id="one", snapshot_id="snap", methodology_version=str(load_methodology()["version"]), total=70,
                    confidence=0.69, coverage_pct=50, categories={"ci": {"status": "ok", "score": 0}},
                    explanation={"raw": {"ci.config_present": False}}),
            m.ScoreHistory(repo_id="one", day=today - timedelta(days=10), total=85, rank=1,
                           categories={}, methodology_version="1.1"),
        ])
        seed_scores(session)
        session.commit()
        filters = dict(language=None, include_unscored=False, min_confidence=0.0,
                       with_ci=None, security_status=None, q=None, sort="score", page=1, page_size=50)
        assert leaderboard(session, **filters)[0].score_delta_30d is None
        count_filters = {key: filters[key] for key in (
            "language", "include_unscored", "min_confidence", "security_status", "q")}
        assert leaderboard_count(session, **count_filters, with_ci=True) == {"total": 0}
        assert leaderboard_count(session, **count_filters, with_ci=False) == {"total": 1}
        session.add(m.ScoreHistory(repo_id="one", day=today - timedelta(days=2), total=75, rank=1,
                                   categories={}, methodology_version=str(load_methodology()["version"])))
        seed_scores(session)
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


def test_compare_uses_only_shared_categories_and_rejects_mixed_versions():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    common = {"code_health": 21, "activity": 18, "docs": 17}
    categories_a = {cid: {"status": "ok", "score": score, "weight": common[cid]}
                    for cid, score in (("code_health", 80), ("activity", 50), ("docs", 90))}
    categories_a["ci"] = {"status": "ok", "score": 0, "weight": 13}
    categories_b = {cid: {"status": "ok", "score": score, "weight": common[cid]}
                    for cid, score in (("code_health", 70), ("activity", 60), ("docs", 80))}
    categories_b["issues"] = {"status": "ok", "score": 100, "weight": 13}
    with Session(engine) as session:
        session.add_all([
            m.Repository(id="a", org_slug="demo", slug="a", web_url="https://example.invalid/a",
                         visibility="public", is_active=True, current_score_id="sa", current_total=60,
                         current_categories=categories_a),
            m.Repository(id="b", org_slug="demo", slug="b", web_url="https://example.invalid/b",
                         visibility="public", is_active=True, current_score_id="sb", current_total=75,
                         current_categories=categories_b),
        ])
        session.add_all([
            m.Snapshot(id="na", repo_id="a", collected_at=datetime.now(UTC), content_hash="a", schema_version="1",
                       size_class="small", coverage={}, data={}),
            m.Snapshot(id="nb", repo_id="b", collected_at=datetime.now(UTC), content_hash="b", schema_version="1",
                       size_class="small", coverage={}, data={}),
        ])
        second_score = m.Score(id="sb", repo_id="b", snapshot_id="nb", methodology_version="1.5", total=75,
                               confidence=0.69, categories=categories_b, explanation={})
        session.add_all([
            m.Score(id="sa", repo_id="a", snapshot_id="na", methodology_version="1.5", total=60,
                    confidence=0.69, categories=categories_a, explanation={}),
            second_score,
        ])
        seed_scores(session)
        session.commit()

        basis = compare(session, repos="demo/a,demo/b")["common_basis"]
        assert basis["status"] == "ok" and basis["different_coverage"] is True
        assert basis["categories"] == ["code_health", "activity", "docs"]
        assert basis["weight_pct"] == 56
        assert basis["scores"] == {"a": 73.4, "b": 69.8}

        second_score.methodology_version = "1.4"
        seed_scores(session)
        session.commit()
        assert compare(session, repos="demo/a,demo/b")["common_basis"]["status"] == "unavailable"
    engine.dispose()
