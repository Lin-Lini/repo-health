"""The same places must be used by pagination, filters and daily history."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from repohealth.api.main import leaderboard, leaderboard_count
from repohealth.db import models as m
from repohealth.history import refresh_ranks
from repohealth.methodology.engine import load_methodology
from repohealth.portfolio import build_portfolio
from tests.test_leaderboard_pagination import seed_scores

FILTERS = dict(language=None, include_unscored=False, min_confidence=0.0, with_ci=None,
               security_status=None, q=None)


def test_ties_do_not_depend_on_popularity_and_history_uses_same_public_scope(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as session:
        for rid, total, likes, lang in [("a", 80, 0, "Python"), ("b", 80, 9999, "Go"), ("c", 70, 0, "Python")]:
            session.add(m.Repository(id=rid, org_slug="org", slug=rid, web_url="https://example.invalid/"+rid,
                         visibility="public", is_active=True, current_total=total, current_confidence=.9,
                         likes_total=likes, last_updated=now if rid == "b" else now - timedelta(days=50), language=lang))
        session.add(m.Repository(id="old", org_slug="org", slug="old", web_url="https://example.invalid/old",
                     visibility="public", is_active=True, current_total=99))
        session.add(m.Repository(id="private", org_slug="org", slug="private", web_url="https://example.invalid/private",
                     visibility="private", is_active=True, current_total=100))
        seed_scores(session)
        old = session.get(m.Repository, "old")
        session.get(m.Score, old.current_score_id).methodology_version = "1.6"
        session.add(m.ScoreHistory(repo_id="old", day=now.replace(hour=0, minute=0, second=0, microsecond=0),
                                  total=99, rank=1, categories={}, methodology_version="1.6"))
        session.commit()
        rows = leaderboard(session, **FILTERS, sort="score", page=1, page_size=50)
        assert [(r.id, r.rank) for r in rows] == [("a", 1), ("b", 1), ("c", 3)]
        assert leaderboard_count(session, **FILTERS) == {"total": 3}
        portfolio = build_portfolio(session, "org")
        assert portfolio["scored"] == 3
        assert portfolio["average_score"] == 76.7
        assert portfolio["methodology_versions"] == [str(load_methodology()["version"])]
        assert next(r for r in portfolio["repos"] if r["slug"] == "old")["total"] is None
        filtered = leaderboard(session, **{**FILTERS, "language": "Python"}, sort="score", page=1, page_size=50)
        assert [(r.id, r.rank) for r in filtered] == [("a", 1), ("c", 3)]
        second = leaderboard(session, **FILTERS, sort="score", page=2, page_size=1)
        assert [(r.id, r.rank) for r in second] == [("b", 1)]

        @contextmanager
        def scope():
            yield session
            session.flush()
        monkeypatch.setattr("repohealth.history.session_scope", scope)
        assert refresh_ranks(datetime.now(UTC)) == 3
        ranks = dict(session.execute(select(m.ScoreHistory.repo_id, m.ScoreHistory.rank)).all())
        assert ranks == {"a": 1, "b": 1, "c": 3, "old": None}
        session.get(m.Score, old.current_score_id).methodology_version = str(load_methodology()["version"])
        session.commit()
        assert leaderboard_count(session, **FILTERS) == {"total": 4}
        old.current_total = 88  # cache and authoritative score disagree
        session.commit()
        assert leaderboard_count(session, **FILTERS) == {"total": 3}
    engine.dispose()


def test_recomputing_old_snapshot_does_not_renew_current_rank_or_portfolio(monkeypatch):
    from repohealth.ranking import eligible_score
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([m.Repository(id=rid, org_slug="org", slug=rid,
            web_url="https://example.invalid/"+rid, visibility="public", is_active=True, current_total=90)
            for rid in ("fresh", "expired", "future")])
        seed_scores(session)
        now = datetime.now(UTC)
        for rid, age in [("fresh", 30), ("expired", 31), ("future", -1)]:
            repo = session.get(m.Repository, rid)
            score = session.get(m.Score, repo.current_score_id)
            session.get(m.Snapshot, score.snapshot_id).collected_at = now - timedelta(days=age)
            score.computed_at = now  # a rescore is not a new observation
            repo.last_analyzed_at = now
        session.commit()
        assert list(session.scalars(select(m.Repository.id).where(eligible_score(now)))) == ["fresh"]
        session.get(m.Snapshot, session.get(m.Score, session.get(m.Repository, "fresh").current_score_id).snapshot_id).collected_at = now
        session.commit()
        assert leaderboard_count(session, **FILTERS) == {"total": 1}
        assert build_portfolio(session, "org")["scored"] == 1

        @contextmanager
        def scope():
            yield session
            session.flush()
        monkeypatch.setattr("repohealth.history.session_scope", scope)
        assert refresh_ranks(now) == 1
        points = {p.repo_id: p for p in session.scalars(select(m.ScoreHistory))}
        assert points["expired"].total is points["expired"].rank is None
        assert points["fresh"].rank == 1
        assert session.get(m.Score, session.get(m.Repository, "expired").current_score_id).total == 90
    engine.dispose()


def test_badge_does_not_present_an_expired_score_as_current(monkeypatch):
    from repohealth.api.main import badge
    monkeypatch.setattr("repohealth.api.main.verify_public_repo", lambda *_: None)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        repo = m.Repository(id="badge", org_slug="org", slug="badge", web_url="https://example.invalid/badge",
                            visibility="public", is_active=True, current_total=92.5)
        session.add(repo)
        seed_scores(session)
        session.commit()
        assert "92/100" in badge("org", "badge", session, label="score").body.decode()
        score = session.get(m.Score, repo.current_score_id)
        session.get(m.Snapshot, score.snapshot_id).collected_at -= timedelta(days=31)
        session.commit()
        assert "нет данных" in badge("org", "badge", session, label="score").body.decode()
    engine.dispose()
