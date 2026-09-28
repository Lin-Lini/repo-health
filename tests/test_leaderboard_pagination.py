"""The result count must match the list filters used by page navigation."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.api.main import leaderboard, leaderboard_count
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
