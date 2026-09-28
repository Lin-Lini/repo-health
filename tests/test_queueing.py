from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.queueing import claim, fail_claim_by_name, finish_claim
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
    monkeypatch.setattr("repohealth.queueing.fail_claim_by_name", lambda org, slug: calls.append((org, slug)))
    with pytest.raises(RuntimeError, match="preflight failed"):
        getattr(tasks, actor_name).fn("org", "repo")
    assert calls == [("org", "repo")]
