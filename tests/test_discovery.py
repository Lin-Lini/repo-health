from contextlib import contextmanager
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.pipeline import _flush_discovery
from repohealth.snapshot.models import RepoMeta


def _session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    return Session(engine)


def _meta(repo_id: str, *, updated: datetime | None = None, counters: dict[str, int] | None = None, empty: bool = False) -> RepoMeta:
    return RepoMeta(
        id=repo_id,
        org="org",
        slug=f"repo-{repo_id}",
        web_url=f"https://sourcecraft.dev/org/repo-{repo_id}",
        last_updated=updated or datetime(2026, 9, 28),
        counters=counters or {"branches": 1, "issues": 1},
        is_empty=empty,
    )


def test_discovery_enqueues_new_and_changed_repositories(monkeypatch):
    session = _session()
    old = datetime(2026, 9, 27)
    same = _meta("same", updated=old, counters={"branches": 1, "issues": 1})
    changed = _meta("changed", updated=old, counters={"branches": 1, "issues": 1})
    empty = _meta("empty", updated=old, empty=True)
    session.add_all([
        m.Repository(
            id=same.id,
            org_slug=same.org,
            slug=same.slug,
            web_url=same.web_url,
            visibility="public",
            is_active=True,
            is_empty=False,
            last_updated=same.last_updated,
            counters=same.counters,
            current_snapshot_hash="hash",
        ),
        m.Repository(
            id=changed.id,
            org_slug=changed.org,
            slug=changed.slug,
            web_url=changed.web_url,
            visibility="public",
            is_active=True,
            is_empty=False,
            last_updated=changed.last_updated,
            counters=changed.counters,
            current_snapshot_hash="hash",
        ),
        m.Repository(
            id=empty.id,
            org_slug=empty.org,
            slug=empty.slug,
            web_url=empty.web_url,
            visibility="public",
            is_active=True,
            is_empty=True,
            last_updated=empty.last_updated,
            counters=empty.counters,
            current_snapshot_hash=None,
        ),
    ])
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda meta: "hot")
    enqueued: list[str] = []
    counts = {"seen": 0, "new": 0, "changed": 0, "enqueued": 0}
    batch = [
        same,
            _meta("changed", updated=old + timedelta(hours=1), counters={"branches": 1, "issues": 1}),
            _meta("new", updated=old, counters={"branches": 1, "issues": 1}),
        _meta("empty", updated=old, empty=True),
    ]

    _flush_discovery(batch, set(), counts, lambda org, slug: enqueued.append(f"{org}/{slug}"))

    assert counts == {"seen": 4, "new": 1, "changed": 2, "enqueued": 2}
    assert enqueued == ["org/repo-changed", "org/repo-new"]
    assert session.get(m.Repository, "changed").last_updated == old + timedelta(hours=1)
    assert session.get(m.Repository, "new").current_snapshot_hash is None


def test_discovery_enqueues_existing_repo_without_snapshot(monkeypatch):
    session = _session()
    meta = _meta("missing-score")
    session.add(
        m.Repository(
            id=meta.id,
            org_slug=meta.org,
            slug=meta.slug,
            web_url=meta.web_url,
            visibility="public",
            is_active=True,
            is_empty=False,
            last_updated=meta.last_updated,
            counters=meta.counters,
            current_snapshot_hash=None,
        )
    )
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda meta: "hot")
    enqueued: list[str] = []
    counts = {"seen": 0, "new": 0, "changed": 0, "enqueued": 0}

    _flush_discovery([meta], set(), counts, lambda org, slug: enqueued.append(f"{org}/{slug}"))

    assert counts == {"seen": 1, "new": 0, "changed": 1, "enqueued": 1}
    assert enqueued == ["org/repo-missing-score"]
