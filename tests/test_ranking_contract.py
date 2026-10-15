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
        assert refresh_ranks(now) == 3
        ranks = dict(session.execute(select(m.ScoreHistory.repo_id, m.ScoreHistory.rank)).all())
        assert ranks == {"a": 1, "b": 1, "c": 3, "old": None}
        session.get(m.Score, old.current_score_id).methodology_version = str(load_methodology()["version"])
        session.commit()
        assert leaderboard_count(session, **FILTERS) == {"total": 4}
        old.current_total = 88  # cache and authoritative score disagree
        session.commit()
        assert leaderboard_count(session, **FILTERS) == {"total": 3}
    engine.dispose()
