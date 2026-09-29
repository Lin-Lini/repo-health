from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.queueing import claim
from repohealth.screening import enqueue_screening, is_heavy, screening_summary, select_screening_candidates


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
        last_updated=now - timedelta(days=idx + 1) if analyzed else now - timedelta(hours=idx),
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


def test_broker_failure_keeps_durable_delivery_for_recovery(monkeypatch):
    session = _session()
    session.add(_repo(1, "hot"))
    session.commit()
    monkeypatch.setattr("repohealth.screening.get_settings", lambda: SimpleNamespace(max_pending_default=1, max_pending_heavy=0))

    def failed_send(_org, _slug):
        raise OSError("broker down")

    result = enqueue_screening(session, enqueue=failed_send, limit=1)

    assert result["enqueued"] == 0
    assert session.get(m.AnalysisClaim, "r1").status == "pending"
    assert session.get(m.AnalysisDispatch, "r1").trigger == "screening"


def test_large_metadata_routes_to_heavy_queue():
    repo = _repo(1, "hot")
    for key, value in (("branches", 100), ("files", 10_000), ("commits", 20_000),
                       ("size_bytes", 500 * 1024 * 1024)):
        repo.counters = {key: value}
        assert is_heavy(repo), key
    repo.counters = {"branches": 1, "files": 999, "commits": 1000}
    assert not is_heavy(repo)


def test_select_screening_candidates_balances_tiers_and_skips_healthy_scored_repos():
    session = _session()
    old_cold = _repo(4, "cold", total=40.0, confidence=0.3, analyzed=True)
    old_cold.last_analyzed_at = datetime.now(UTC) - timedelta(days=10)
    old_cold.last_updated = old_cold.last_analyzed_at - timedelta(days=1)
    session.add_all([
        _repo(1, "hot", total=80.0, confidence=0.9, analyzed=True),
        _repo(2, "hot"),
        _repo(3, "warm"),
        old_cold,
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
    old_cold = _repo(4, "cold", total=30.0, confidence=0.2, analyzed=True)
    old_cold.last_analyzed_at = datetime.now(UTC) - timedelta(days=10)
    old_cold.last_updated = old_cold.last_analyzed_at - timedelta(days=1)
    session.add_all([
        _repo(1, "hot"),
        _repo(2, "hot"),
        _repo(3, "warm"),
        old_cold,
    ])
    session.commit()

    candidates = select_screening_candidates(session, limit=4, per_tier=1)

    assert len(candidates) == 4
    assert len({r.id for r in candidates}) == 4


def test_recent_low_coverage_score_waits_for_new_evidence():
    session = _session()
    sparse = _repo(1, "hot", total=40.0, confidence=0.2, analyzed=True)
    sparse.last_analyzed_at = datetime.now(UTC) - timedelta(hours=2)
    sparse.last_updated = sparse.last_analyzed_at - timedelta(days=1)
    session.add(sparse)
    session.commit()

    assert select_screening_candidates(session) == []

    sparse.last_updated = datetime.now(UTC)
    session.commit()
    assert [repo.id for repo in select_screening_candidates(session)] == ["r1"]


def test_recent_complete_run_without_a_score_is_not_retried_immediately():
    session = _session()
    repo = _repo(1, "no_signal", analyzed=True)
    repo.last_analyzed_at = datetime.now(UTC) - timedelta(hours=2)
    repo.last_updated = repo.last_analyzed_at - timedelta(days=1)
    repo.last_run_status = "done"
    session.add(repo)
    session.commit()
    assert select_screening_candidates(session) == []

    repo.last_run_status = "partial"
    session.commit()
    assert [row.id for row in select_screening_candidates(session)] == ["r1"]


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


def test_queue_capacity_reaches_each_tier(monkeypatch):
    session = _session()
    tiers = ("hot", "warm", "cold", "no_signal")
    session.add_all(_repo(idx, tier) for idx, tier in enumerate(tiers * 2, 1))
    session.commit()
    monkeypatch.setattr("repohealth.screening.get_settings", lambda: SimpleNamespace(max_pending_default=4, max_pending_heavy=0))
    sent: list[str] = []

    result = enqueue_screening(session, enqueue=lambda org, slug: sent.append(f"{org}/{slug}"), limit=8, per_tier=2)

    assert result["enqueued"] == 4
    assert result["enqueued_by_tier"] == {tier: 1 for tier in tiers}
    assert sent == ["org1/repo1", "org2/repo2", "org3/repo3", "org4/repo4"]


def test_screening_rechecks_changed_scored_repo_and_deduplicates_queue():
    session = _session()
    changed = _repo(1, "hot", total=80.0, confidence=0.9, analyzed=True)
    changed.last_updated = datetime.now(UTC)
    session.add_all([changed, _repo(2, "hot")])
    session.commit()
    sent: list[str] = []

    def send(org: str, slug: str) -> None:
        sent.append(f"{org}/{slug}")

    first = enqueue_screening(session, enqueue=send, limit=2, per_tier=2)
    session.commit()
    second = enqueue_screening(session, enqueue=send, limit=2, per_tier=2)

    assert first["enqueued"] == 2
    assert second["enqueued"] == 0
    assert sorted(sent) == ["org1/repo1", "org2/repo2"]
    assert screening_summary(session)["pending_default"] == 2


def test_active_claim_excludes_repo_until_expiry():
    session = _session()
    session.add(_repo(1, "hot"))
    session.commit()
    assert claim(session, "r1", "default") is True
    session.commit()
    assert claim(session, "r1", "default") is False
    assert select_screening_candidates(session) == []
