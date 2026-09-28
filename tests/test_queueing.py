from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.queueing import claim, fail_claim_by_name, finish_claim, pending_count, recover_dispatches, start_claim_by_name
from repohealth.scheduler.main import enqueue_due


def test_completed_claim_frees_slot_and_failed_claim_has_retry_delay(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo"))
        session.commit()

        @contextmanager
        def scope():
            yield session
            session.commit()

        monkeypatch.setattr("repohealth.queueing.session_scope", scope)
        assert claim(session, "r1", "default")
        session.commit()
        finish_claim("r1", "done", 72.0)
        assert session.get(m.AnalysisClaim, "r1") is None

        assert claim(session, "r1", "default")
        session.commit()
        finish_claim("r1", "failed", None)
        row = session.get(m.AnalysisClaim, "r1")
        assert row.status == "cooldown"
        assert row.expires_at.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(minutes=50)
        assert claim(session, "r1", "default") is False
    engine.dispose()


def test_periodic_scheduler_enqueues_new_repo_once(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(m.Repository(id="new", org_slug="org", slug="new", web_url="https://example.invalid/new",
                                 visibility="public", is_active=True, tier="hot", counters={"branches": 1}))
        session.commit()

        @contextmanager
        def scope():
            yield session
            session.commit()

        sent = []
        monkeypatch.setattr("repohealth.scheduler.main.session_scope", scope)
        monkeypatch.setattr("repohealth.worker.tasks.analyze_repo.send", lambda *args: sent.append(args))
        assert enqueue_due(batch=10) == 1
        assert enqueue_due(batch=10) == 0
        assert sent == [("org", "new", "schedule")]
    engine.dispose()


def test_preflight_failure_moves_claim_to_cooldown(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo"))
        session.commit()

        @contextmanager
        def scope():
            yield session
            session.commit()

        monkeypatch.setattr("repohealth.queueing.session_scope", scope)
        assert claim(session, "r1", "default")
        session.commit()
        fail_claim_by_name("org", "repo")
        row = session.get(m.AnalysisClaim, "r1")
        assert row.status == "cooldown"
        assert row.expires_at.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(minutes=50)
    engine.dispose()


@pytest.mark.parametrize("actor_name", ["analyze_repo", "analyze_repo_heavy"])
def test_worker_cleans_claim_when_analysis_raises(monkeypatch, actor_name):
    from repohealth.worker import tasks

    calls: list[tuple[str, str]] = []

    def fail(*args, **kwargs):
        raise RuntimeError("preflight failed")

    monkeypatch.setattr("repohealth.pipeline.analyze_repository", fail)
    monkeypatch.setattr("repohealth.queueing.start_claim_by_name", lambda org, slug: True)
    monkeypatch.setattr("repohealth.queueing.fail_claim_by_name", lambda org, slug: calls.append((org, slug)))
    with pytest.raises(RuntimeError, match="preflight failed"):
        getattr(tasks, actor_name).fn("org", "repo")
    assert calls == [("org", "repo")]


def test_delivery_recovers_after_crash_and_redis_loss_without_duplicate_analysis(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)

    @contextmanager
    def scope():
        with Session(engine) as session:
            yield session
            session.commit()

    monkeypatch.setattr("repohealth.queueing.session_scope", scope)
    start = datetime.now(UTC)
    with scope() as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo",
                                 visibility="public", is_active=True))
    with scope() as session:
        assert claim(session, "r1", "default", start, trigger="screening")

    sent = []

    def send(*args):
        sent.append(args)
    assert recover_dispatches(send_default=send, send_heavy=send, now=start + timedelta(seconds=1)) == 1
    assert sent == [("org", "repo", "screening")]
    with scope() as session:
        assert session.get(m.AnalysisClaim, "r1").status == "dispatched"
        assert pending_count(session, "default") == 1
        assert session.get(m.AnalysisDispatch, "r1").attempts == 1

    assert recover_dispatches(send_default=send, send_heavy=send, now=start + timedelta(minutes=1)) == 0
    assert recover_dispatches(send_default=send, send_heavy=send, now=start + timedelta(minutes=11)) == 1
    assert len(sent) == 2
    assert start_claim_by_name("org", "repo") is True
    assert start_claim_by_name("org", "repo") is False
    finish_claim("r1", "done", 80.0)
    assert recover_dispatches(send_default=send, send_heavy=send, now=start + timedelta(minutes=22)) == 0
    with scope() as session:
        assert session.get(m.AnalysisClaim, "r1") is None
        assert session.get(m.AnalysisDispatch, "r1") is None
    engine.dispose()


def test_recovery_backs_off_when_broker_is_down(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)

    @contextmanager
    def scope():
        with Session(engine) as session:
            yield session
            session.commit()

    monkeypatch.setattr("repohealth.queueing.session_scope", scope)
    start = datetime.now(UTC)
    with scope() as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo",
                                 visibility="public", is_active=True))
    with scope() as session:
        assert claim(session, "r1", "default", start)

    def broken(*_args):
        raise ConnectionError("Redis down")

    assert recover_dispatches(send_default=broken, send_heavy=broken, now=start + timedelta(seconds=1)) == 0
    with scope() as session:
        dispatch = session.get(m.AnalysisDispatch, "r1")
        assert dispatch.attempts == 1
        assert dispatch.next_attempt_at.replace(tzinfo=UTC) > start + timedelta(minutes=9)
        assert pending_count(session, "default") == 1
    assert recover_dispatches(send_default=broken, send_heavy=broken, now=start + timedelta(minutes=1)) == 0
    engine.dispose()


def test_duplicate_broker_messages_execute_public_analysis_only_once(monkeypatch):
    from repohealth.worker import tasks

    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)

    @contextmanager
    def scope():
        with Session(engine) as session:
            yield session
            session.commit()

    monkeypatch.setattr("repohealth.queueing.session_scope", scope)
    with scope() as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo",
                                 visibility="public", is_active=True))
    with scope() as session:
        assert claim(session, "r1", "default", trigger="screening")

    calls = []

    def analyze(*_args, **_kwargs):
        calls.append("analysis")
        return SimpleNamespace(repo_id="r1", status="done", total=80.0)

    monkeypatch.setattr("repohealth.pipeline.analyze_repository", analyze)
    tasks.analyze_repo.fn("org", "repo", "screening")
    tasks.analyze_repo.fn("org", "repo", "screening")

    assert calls == ["analysis"]
    engine.dispose()


def test_stale_running_claim_is_retried_after_worker_lease(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)

    @contextmanager
    def scope():
        with Session(engine) as session:
            yield session
            session.commit()

    monkeypatch.setattr("repohealth.queueing.session_scope", scope)
    now = datetime.now(UTC)
    with scope() as session:
        session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo",
                                 visibility="public", is_active=True))
    with scope() as session:
        assert claim(session, "r1", "default", now)
    assert start_claim_by_name("org", "repo") is True
    with scope() as session:
        session.get(m.AnalysisDispatch, "r1").started_at = now - timedelta(hours=2)

    sent = []

    def send(*args):
        sent.append(args)

    assert recover_dispatches(send_default=send, send_heavy=send, now=now + timedelta(seconds=1)) == 1
    assert sent == [("org", "repo", "schedule")]
    with scope() as session:
        assert session.get(m.AnalysisClaim, "r1").status == "dispatched"
    engine.dispose()
