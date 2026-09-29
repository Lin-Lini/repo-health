from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.pipeline import _flush_discovery, discover_catalog
from repohealth.snapshot.models import RepoMeta
from repohealth.sourcecraft.client import ApiError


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

    assert counts == {"seen": 4, "new": 1, "changed": 1, "enqueued": 2}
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

    assert counts == {"seen": 1, "new": 0, "changed": 0, "enqueued": 1}
    assert enqueued == ["org/repo-missing-score"]


@pytest.mark.parametrize("new_first", [False, True])
def test_recreated_path_uses_current_sourcecraft_id_without_old_score(monkeypatch, new_first):
    session = _session()
    old = _meta("old").model_copy(update={"slug": "reused", "web_url": "https://sourcecraft.dev/org/reused"})
    new = _meta("new").model_copy(update={"slug": "reused", "web_url": "https://sourcecraft.dev/org/reused"})
    session.add(m.Repository(id=old.id, org_slug="org", slug="reused", web_url=old.web_url,
                             visibility="public", is_active=True, current_total=75.0,
                             current_snapshot_hash="old-hash"))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def repo(self, org, slug):
            assert (org, slug) == ("org", "reused")
            return {"id": new.id}

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda _meta: "hot")
    counts = {"seen": 0, "new": 0, "changed": 0, "enqueued": 0}
    batch = [new, old] if new_first else [old, new]
    _flush_discovery(batch, set(), counts, None, client=Client())

    assert session.get(m.Repository, new.id).slug == "reused"
    assert session.get(m.Repository, new.id).is_active is True
    retired = session.get(m.Repository, old.id)
    assert retired.slug == f"__superseded__{old.id}"
    assert retired.is_active is False
    assert retired.current_total is None
    assert retired.current_snapshot_hash is None
    assert counts["new"] == 1


def test_full_discovery_supplements_global_list_with_priority_organization(monkeypatch):
    session = _session()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            assert limit is None
            yield _meta("global")

        def public_repo_page(self, page_token=None, page_size=100):
            assert page_token is None
            return [_meta("global")], None

        def org_repos(self, org):
            assert org == "org"
            yield _meta("global")  # Дубликат из общего списка не должен учитываться дважды.
            yield _meta("missing")

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="org", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))
    monkeypatch.setattr("repohealth.pipeline.parse_repo", lambda raw: raw)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda _meta: "hot")

    counts = discover_catalog()
    assert counts["seen"] == 2
    assert counts["org_added"] == 1
    assert session.get(m.Repository, "missing").is_active is True
    run = session.query(m.DiscoveryRun).one()
    assert run.status == "completed"
    assert run.seen == 2
    assert run.org_added == 1
    assert run.finished_at is not None


def test_priority_organization_failure_does_not_hide_its_existing_repositories(monkeypatch):
    session = _session()
    old = datetime(2026, 9, 27)
    session.add_all([
        m.Repository(id="keep", org_slug="org", slug="keep", web_url="https://example.invalid/keep",
                     visibility="public", is_active=True, seen_at=old),
        m.Repository(id="retire", org_slug="other", slug="retire", web_url="https://example.invalid/retire",
                     visibility="public", is_active=True, seen_at=old),
    ])
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            return iter(())

        def public_repo_page(self, page_token=None, page_size=100):
            return [], None

        def org_repos(self, _org):
            raise ApiError(429)

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="org", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))

    counts = discover_catalog()
    assert counts["deactivated"] == 1
    assert session.get(m.Repository, "keep").is_active is True
    assert session.get(m.Repository, "retire").is_active is False
    run = session.query(m.DiscoveryRun).one()
    assert run.status == "partial"
    assert run.failed_orgs == ["org"]


def test_failed_full_discovery_preserves_catalog_and_records_progress(monkeypatch):
    session = _session()
    session.add(m.Repository(id="old", org_slug="org", slug="old", web_url="https://example.invalid/old",
                             visibility="public", is_active=True, seen_at=datetime(2026, 9, 27)))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            yield _meta("new")
            raise ApiError(429)

        def public_repo_page(self, page_token=None, page_size=100):
            if page_token is None:
                return [_meta("new")], "next"
            raise ApiError(429)

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))
    monkeypatch.setattr("repohealth.pipeline.parse_repo", lambda raw: raw)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda _meta: "hot")

    with pytest.raises(ApiError):
        discover_catalog()

    assert session.get(m.Repository, "old").is_active is True
    assert session.query(m.DiscoveryRun).one().status == "failed"
    assert session.query(m.DiscoveryRun).one().stop_reason == "HTTP_429"
    checkpoint = session.get(m.CatalogCheckpoint, "public")
    assert checkpoint.page_token == "next"
    assert checkpoint.processed == 1

    class ResumeClient(Client):
        def public_repo_page(self, page_token=None, page_size=100):
            assert page_token == "next"
            return [_meta("later")], None

    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", ResumeClient)
    resumed = discover_catalog()
    assert resumed["seen"] == 1
    assert session.get(m.Repository, "new").is_active is True
    assert session.get(m.Repository, "later").is_active is True
    assert session.get(m.Repository, "old").is_active is False
    assert session.get(m.CatalogCheckpoint, "public").page_token is None
    assert session.query(m.DiscoveryRun).order_by(m.DiscoveryRun.started_at.desc()).first().status == "completed"


def test_expired_catalog_cursor_restarts_safely(monkeypatch):
    session = _session()
    session.add(m.CatalogCheckpoint(source="public", page_token="expired", cycle_started_at=datetime(2026, 9, 27),
                                    updated_at=datetime(2026, 9, 27), processed=100, page_size=100))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    requested = []

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def public_repo_page(self, page_token=None, page_size=100):
            requested.append(page_token)
            if page_token == "expired":
                raise ApiError(400, "BadPageToken")
            return [_meta("fresh")], None

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))
    monkeypatch.setattr("repohealth.pipeline.parse_repo", lambda raw: raw)
    monkeypatch.setattr("repohealth.pipeline.compute_tier", lambda _meta: "hot")

    discover_catalog()

    assert requested == ["expired", None]
    assert session.get(m.Repository, "fresh").is_active is True
    assert session.query(m.DiscoveryRun).one().status == "completed"


def test_large_catalog_shrink_requires_another_confirmed_crawl(monkeypatch):
    session = _session()
    session.add_all(m.Repository(id=f"old-{i}", org_slug="org", slug=f"old-{i}",
                                 web_url=f"https://example.invalid/old-{i}", visibility="public", is_active=True,
                                 seen_at=datetime(2026, 9, 27)) for i in range(150))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            return iter(())

        def public_repo_page(self, page_token=None, page_size=100):
            return [], None

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))

    discover_catalog()

    assert session.query(m.Repository).filter(m.Repository.is_active.is_(True)).count() == 150
    run = session.query(m.DiscoveryRun).one()
    assert run.status == "partial"
    assert run.stop_reason.startswith("catalog_shrink_guard:")

    discover_catalog()

    assert session.query(m.Repository).filter(m.Repository.is_active.is_(True)).count() == 0
    latest = session.query(m.DiscoveryRun).order_by(m.DiscoveryRun.started_at.desc()).first()
    assert latest.status == "completed"
    assert latest.deactivated == 150


def test_requested_repo_is_rechecked_when_global_catalog_omits_it(monkeypatch):
    session = _session()
    session.add(m.Repository(id="pinned", org_slug="org", slug="pinned", web_url="https://example.invalid/pinned",
                             visibility="public", is_active=True, seen_at=datetime(2026, 9, 27), current_total=80.0))
    session.add(m.CatalogPin(repo_id="pinned", verified_at=datetime(2026, 9, 27)))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    state = {"visibility": "public"}

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            return iter(())

        def public_repo_page(self, page_token=None, page_size=100):
            return [], None

        def repo(self, org, slug):
            assert (org, slug) == ("org", "pinned")
            return {"id": "pinned", "organization": {"slug": org}, "slug": slug,
                    "visibility": state["visibility"], "counters": {"branches": 1}}

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))

    discover_catalog()
    assert session.get(m.Repository, "pinned").is_active is True
    assert session.query(m.DiscoveryRun).order_by(m.DiscoveryRun.started_at.desc()).first().status == "completed"

    state["visibility"] = "private"
    discover_catalog()
    assert session.get(m.Repository, "pinned").is_active is False
    assert session.get(m.Repository, "pinned").current_total is None
    assert session.get(m.CatalogPin, "pinned") is None


def test_transient_pin_error_does_not_remove_requested_repo(monkeypatch):
    session = _session()
    session.add(m.Repository(id="pinned", org_slug="org", slug="pinned", web_url="https://example.invalid/pinned",
                             visibility="public", is_active=True, seen_at=datetime(2026, 9, 27)))
    session.add(m.CatalogPin(repo_id="pinned", verified_at=datetime(2026, 9, 27)))
    session.commit()

    @contextmanager
    def scope():
        yield session
        session.commit()

    class Client:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def discover_public_repos(self, limit=None):
            return iter(())

        def public_repo_page(self, page_token=None, page_size=100):
            return [], None

        def repo(self, _org, _slug):
            raise ApiError(429)

    monkeypatch.setattr("repohealth.pipeline.session_scope", scope)
    monkeypatch.setattr("repohealth.pipeline.SourceCraftClient", Client)
    monkeypatch.setattr("repohealth.pipeline.sourcecraft_service_token", lambda **_kwargs: "test")
    monkeypatch.setattr("repohealth.pipeline.get_settings", lambda: SimpleNamespace(
        discovery_priority_orgs="", sc_api_base="https://example.invalid", sc_rate_limit_rps=1))

    discover_catalog()
    assert session.get(m.Repository, "pinned").is_active is True
    run = session.query(m.DiscoveryRun).one()
    assert run.status == "partial"
    assert run.stop_reason == "pin_error"


def test_stats_uses_last_completed_crawl_not_latest_repository_seen_at(monkeypatch):
    from repohealth.api.main import stats

    session = _session()
    completed = datetime(2026, 9, 27, 10, 0)
    partial = datetime(2026, 9, 28, 10, 0)
    session.add(m.Repository(id="r1", org_slug="org", slug="repo", web_url="https://example.invalid/repo",
                             visibility="public", is_active=True, seen_at=partial))
    session.add_all([
        m.DiscoveryRun(status="completed", started_at=completed - timedelta(hours=1), updated_at=completed,
                       finished_at=completed, seen=100),
        m.DiscoveryRun(status="partial", started_at=partial - timedelta(hours=1), updated_at=partial,
                       finished_at=partial, seen=60, stop_reason="HTTP_429"),
    ])
    session.add(m.CatalogCheckpoint(source="public", page_token="next-page", cycle_started_at=completed,
                                    updated_at=partial, processed=120, page_size=100))
    session.commit()
    monkeypatch.setattr("repohealth.runtime_settings.sourcecraft_pat_configured", lambda **_kwargs: False)

    result = stats(session)

    assert result["sync"]["catalog_synced_at"] == completed
    assert result["sync"]["latest_discovery"]["status"] == "partial"
    assert result["sync"]["latest_discovery"]["stop_reason"] == "HTTP_429"
    assert result["sync"]["catalog_cycle_processed"] == 120
    assert result["sync"]["catalog_resume_pending"] is True
