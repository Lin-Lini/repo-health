"""Offline rescoring must never publish a user's private snapshot."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.methodology.engine import score_snapshot
from repohealth.rescore import _latest_snapshot, _persist_score
from tests.scenarios.factory import healthy


def test_failed_rescore_savepoint_preserves_old_result_and_next_repo_is_ranked(monkeypatch):
    from repohealth import rescore
    from repohealth.api.main import leaderboard
    from repohealth.history import refresh_ranks
    from tests.scenarios.test_evidence_methodology import complete
    from tests.test_ranking_contract import FILTERS

    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)

    @contextmanager
    def scope():
        with Session(engine) as session, session.begin():
            yield session

    monkeypatch.setattr(rescore, "session_scope", scope)
    monkeypatch.setattr("repohealth.history.session_scope", scope)
    snap = complete()

    class SnapshotClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return snap.collected_at.astimezone(tz or UTC)

    # This scenario tests transaction isolation, with observations fresh at the
    # scenario date. Ranking-expiry scenarios are covered separately.
    monkeypatch.setattr("repohealth.ranking.datetime", SnapshotClock)
    monkeypatch.setattr("repohealth.history.datetime", SnapshotClock)
    with scope() as session:
        for rid in ("bad", "good"):
            repo = m.Repository(id=rid, org_slug="org", slug=rid, visibility="public", is_active=True,
                                web_url="https://example.invalid/" + rid, current_snapshot_hash="previous", current_total=88)
            session.add(repo)
            session.flush()
            run = m.AnalysisRun(repo_id=rid, trigger="schedule", kind="full", status="done")
            session.add(run)
            session.flush()
            session.add(m.Snapshot(repo_id=rid, run_id=run.id, collected_at=snap.collected_at,
                                   content_hash="previous", schema_version=snap.schema_version,
                                   size_class=snap.size_class, coverage={}, data=snap.model_dump(mode="json")))

    original = rescore._persist_score

    def fail_after_flush(session, repo, row):
        result = original(session, repo, row)
        if repo.id == "bad":
            # A real database constraint failure leaves the transaction unusable
            # unless the whole repository update is protected by a savepoint.
            session.execute(m.Repository.__table__.insert().values(id="bad", org_slug="org", slug="bad", web_url="duplicate"))
        return result

    monkeypatch.setattr(rescore, "_persist_score", fail_after_flush)
    assert rescore.rescore_all(batch=2) == {"scored": 1, "skipped": 0, "failed": 1}
    assert refresh_ranks() == 1
    with scope() as session:
        bad, good = session.get(m.Repository, "bad"), session.get(m.Repository, "good")
        assert bad.current_total == 88 and bad.current_snapshot_hash == "previous" and bad.current_score_id is None
        assert good.current_total == score_snapshot(snap).total
        rows = leaderboard(session, **FILTERS, sort="score", page=1, page_size=50)
        assert [(r.id, r.rank) for r in rows] == [("good", 1)]
    engine.dispose()


def test_rescore_selects_shared_snapshot_even_when_user_snapshot_is_newer():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as session:
        repo = m.Repository(id="repo-id", org_slug="org", slug="repo",
                            web_url="https://sourcecraft.dev/org/repo", visibility="public")
        session.add(repo)
        for who, at in ((None, now - timedelta(hours=1)), ("alice", now)):
            run = m.AnalysisRun(repo_id=repo.id, trigger="user" if who else "schedule",
                                requested_by=who, kind="full", status="done")
            session.add(run)
            session.flush()
            session.add(m.Snapshot(repo_id=repo.id, run_id=run.id, collected_at=at,
                                   content_hash=who or "shared", schema_version="1",
                                   size_class="small", coverage={}, data={}))
        session.flush()
        assert _latest_snapshot(session, repo).content_hash == "shared"
    engine.dispose()


def test_rescore_updates_hash_contract_and_uses_collection_time():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    snap = healthy()
    snap.git.last_commit_at = snap.collected_at - timedelta(days=80)
    with Session(engine) as session:
        repo = m.Repository(id="h", org_slug="org", slug="healthy",
                            web_url="https://sourcecraft.dev/org/healthy", visibility="public",
                            current_snapshot_hash="legacy")
        session.add(repo)
        session.flush()
        row = m.Snapshot(repo_id=repo.id, collected_at=snap.collected_at,
                         content_hash="legacy", schema_version=snap.schema_version,
                         size_class=snap.size_class, coverage={}, data=snap.model_dump(mode="json"))
        session.add(row)
        session.flush()
        score = _persist_score(session, repo, row)
        assert score.total == score_snapshot(snap).total
        assert row.content_hash == repo.current_snapshot_hash == snap.content_hash()
    engine.dispose()


def test_unscored_recalculation_replaces_stale_published_score(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    snap = healthy()
    monkeypatch.setattr("repohealth.rescore.score_snapshot", lambda _snapshot: SimpleNamespace(
        as_row=lambda: {"methodology_version": "1.7", "total": None, "confidence": 0,
                        "coverage_pct": 0, "categories": {}, "explanation": {}, "strengths": [],
                        "weaknesses": [], "flags": []}, recommendations=[]))
    with Session(engine) as session:
        repo = m.Repository(id="h", org_slug="org", slug="healthy", web_url="https://sourcecraft.dev/org/healthy",
                            visibility="public", current_score_id="old", current_total=72, current_snapshot_hash="old-hash")
        session.add(repo)
        session.flush()
        row = m.Snapshot(repo_id=repo.id, collected_at=snap.collected_at, content_hash="new-hash",
                         schema_version=snap.schema_version, size_class=snap.size_class,
                         coverage={}, data=snap.model_dump(mode="json"))
        session.add(row)
        session.flush()
        result = _persist_score(session, repo, row)
        assert result.total is None
        assert repo.current_score_id == result.id
        assert repo.current_total is None
        assert repo.current_snapshot_hash == snap.content_hash()
    engine.dispose()
