"""Scheduled refresh must share limited queue slots between activity tiers."""
from contextlib import contextmanager
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.scheduler.main import enqueue_due


def test_due_queue_does_not_starve_later_tiers(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            m.Repository(id=f"r{idx}", org_slug="org", slug=f"r{idx}", web_url=f"https://example.invalid/r{idx}",
                         visibility="public", is_active=True, tier=tier, is_empty=False, counters={})
            for idx, tier in enumerate(("hot", "hot", "warm", "warm", "cold"), 1)
        )
        session.commit()

    @contextmanager
    def db_session():
        with Session(engine) as session:
            yield session

    settings = SimpleNamespace(tier_hot_hours=12, tier_warm_hours=24, tier_cold_hours=168,
                               max_pending_default=2, max_pending_heavy=0)
    monkeypatch.setattr("repohealth.scheduler.main.get_settings", lambda: settings)
    monkeypatch.setattr("repohealth.scheduler.main.session_scope", db_session)
    sent: list[str] = []
    monkeypatch.setattr("repohealth.worker.tasks.analyze_repo.send", lambda org, slug, trigger: sent.append(slug))

    assert enqueue_due(batch=5) == 2
    assert sent == ["r1", "r3"]
    engine.dispose()
