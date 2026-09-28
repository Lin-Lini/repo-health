from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.screening import enqueue_screening, screening_summary, select_screening_candidates


def _session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    return Session(engine)


def _repo(idx: int, tier: str, *, total=None, confidence=None, analyzed=False, empty=False, branches=1) -> m.Repository:
    now = datetime(2026, 9, 28, tzinfo=UTC)
    return m.Repository(
        id=f"r{idx}",
        org_slug=f"org{idx}",
        slug=f"repo{idx}",
        web_url=f"https://sourcecraft.dev/org{idx}/repo{idx}",
        visibility="public",
        is_active=True,
        is_empty=empty,
        tier=tier,
        current_total=total,
        current_confidence=confidence,
        last_analyzed_at=now - timedelta(days=idx) if analyzed else None,
        last_updated=now - timedelta(hours=idx),
        rating_value=100 - idx,
        counters={"branches": branches},
        has_signals=tier in {"hot", "warm"},
    )


def test_screening_summary_reports_catalog_coverage():
    session = _session()
    session.add_all([
        _repo(1, "hot", total=80.0, confidence=0.9, analyzed=True),
        _repo(2, "hot"),
        _repo(3, "cold", total=50.0, confidence=0.4, analyzed=True),
        _repo(4, "empty", empty=True),
    ])
    session.commit()

    summary = screening_summary(session)

    assert summary["total"] == 4
    assert summary["scored"] == 2
    assert summary["unanalyzed"] == 2
    assert summary["coverage_pct"] == 50.0
    assert summary["needs_screening"] == 2  # empty repos are counted in catalog, but not queued for screening
    assert {x["tier"]: x["needs_screening"] for x in summary["by_tier"]}["hot"] == 1


def test_select_screening_candidates_balances_tiers_and_skips_healthy_scored_repos():
    session = _session()
    session.add_all([
        _repo(1, "hot", total=80.0, confidence=0.9, analyzed=True),
        _repo(2, "hot"),
        _repo(3, "warm"),
        _repo(4, "cold", total=40.0, confidence=0.3, analyzed=True),
        _repo(5, "no_signal"),
        _repo(6, "empty", empty=True),
    ])
    session.commit()

    candidates = select_screening_candidates(session, limit=4, per_tier=1)

    assert [r.tier for r in candidates] == ["hot", "warm", "cold", "no_signal"]
    assert "r1" not in {r.id for r in candidates}
    assert "r6" not in {r.id for r in candidates}


def test_select_screening_candidates_fills_without_duplicates():
    session = _session()
    session.add_all([
        _repo(1, "hot"),
        _repo(2, "hot"),
        _repo(3, "warm"),
        _repo(4, "cold", total=30.0, confidence=0.2, analyzed=True),
    ])
    session.commit()

    candidates = select_screening_candidates(session, limit=4, per_tier=1)

    assert len(candidates) == 4
    assert len({r.id for r in candidates}) == 4


def test_enqueue_screening_routes_heavy_repositories():
    session = _session()
    session.add_all([_repo(1, "hot"), _repo(2, "warm", branches=150)])
    session.commit()
    normal: list[str] = []
    heavy: list[str] = []

    result = enqueue_screening(
        session,
        enqueue=lambda org, slug: normal.append(f"{org}/{slug}"),
        enqueue_heavy=lambda org, slug: heavy.append(f"{org}/{slug}"),
        limit=2,
        per_tier=1,
    )

    assert result["enqueued"] == 2
    assert normal == ["org1/repo1"]
    assert heavy == ["org2/repo2"]
