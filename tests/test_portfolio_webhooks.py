import hashlib
import hmac
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.methodology.engine import load_methodology
from repohealth.portfolio import build_portfolio
from repohealth.webhooks import already_analyzed_push, recover_webhook_pushes, verify_push

VERSION = str(load_methodology()["version"])


def test_portfolio_alert_requires_public_comparable_evidence():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as session:
        repo = m.Repository(id="repo-1", org_slug="team", slug="app", web_url="https://sourcecraft.dev/team/app",
                            visibility="public", is_active=True, seen_at=now, current_total=55,
                            current_confidence=.8, current_score_id="new", current_categories={"docs": {"status": "ok", "score": 55}})
        session.add(repo)
        session.add_all([
            m.Snapshot(id="snap-old", repo_id=repo.id, collected_at=now-timedelta(days=1), content_hash="old", schema_version="1", size_class="small", coverage={}, data={}),
            m.Snapshot(id="snap-new", repo_id=repo.id, collected_at=now, content_hash="new", schema_version="1", size_class="small", coverage={}, data={}),
            m.Score(id="old", repo_id=repo.id, snapshot_id="snap-old", methodology_version=VERSION, total=70,
                    confidence=.8, categories={"docs": {"status": "ok", "score": 70}}, explanation={},
                    computed_at=now-timedelta(days=1)),
            m.Score(id="new", repo_id=repo.id, snapshot_id="snap-new", methodology_version=VERSION, total=55,
                    confidence=.8, categories={"docs": {"status": "ok", "score": 55}}, explanation={}, computed_at=now),
            m.AnalysisRun(repo_id=repo.id, trigger="schedule", status="done", score_id="old", snapshot_id="snap-old"),
            m.AnalysisRun(repo_id=repo.id, trigger="webhook", status="done", score_id="new", snapshot_id="snap-new"),
            m.ScoreHistory(repo_id=repo.id, day=now-timedelta(days=1), total=70, categories={}, methodology_version=VERSION),
            m.ScoreHistory(repo_id=repo.id, day=now, total=55, categories={}, methodology_version=VERSION),
        ])
        session.commit()
        result = build_portfolio(session, "team")
        assert result["average_score"] == 55
        assert result["history"][-1]["scored"] == 1
        assert result["alerts"][0]["decline"]["delta"] == -15
        session.get(m.Snapshot, "snap-old").content_hash = "new"
        session.commit()
        assert build_portfolio(session, "team")["alerts"] == []
        session.get(m.Snapshot, "snap-new").data = {"meta": {"head_sha": "a" * 40}}
        session.commit()
        assert already_analyzed_push(session, repo, "a" * 40)
        session.get(m.Snapshot, "snap-old").content_hash = "old"
        session.get(m.Score, "old").methodology_version = "0"
        session.commit()
        assert build_portfolio(session, "team")["alerts"] == []
        session.get(m.Score, "old").methodology_version = VERSION
        session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.score_id == "old")).requested_by = "user"
        session.commit()
        assert build_portfolio(session, "team")["alerts"] == []


def test_decline_notice_survives_unchanged_rescan():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as session:
        session.add(m.Repository(id="r", org_slug="team", slug="app", web_url="https://sourcecraft.dev/team/app",
                                 visibility="public", is_active=True, current_score_id="repeat", current_total=55,
                                 current_categories={"docs": {"status": "ok", "score": 55}}))
        for sid, sha, total, offset in [("old", "hash-old", 70, -2), ("new", "hash-new", 55, -1),
                                        ("repeat", "hash-new", 55, 0)]:
            stamp = now + timedelta(days=offset)
            session.add(m.Snapshot(id=sid, repo_id="r", collected_at=stamp, content_hash=sha,
                                   schema_version="1", size_class="small", coverage={}, data={}))
            session.add(m.Score(id=sid, repo_id="r", snapshot_id=sid, methodology_version=VERSION, total=total,
                                confidence=.8, categories={"docs": {"status": "ok", "score": total}},
                                explanation={}, computed_at=stamp))
            session.add(m.AnalysisRun(repo_id="r", trigger="schedule", status="done", score_id=sid, snapshot_id=sid))
        session.commit()
        assert build_portfolio(session, "team")["alerts"][0]["decline"]["delta"] == -15


def test_signed_sourcecraft_push_only_accepts_default_branch(monkeypatch):
    key = "secret-key-for-sourcecraft-webhook-123"
    monkeypatch.setenv("SOURCECRAFT_WEBHOOK_KEYS", json.dumps({"42": key}))
    get_settings.cache_clear()
    payload = {"header": {"type": "repository.push", "id": "evt", "repository_id": "repo-1"},
               "repository": {"id": "repo-1", "default_branch": "main"},
               "ref_update": {"ref": "refs/heads/main", "after_sha": "a"*40},
               "is_default_branch_updated": True}
    body = json.dumps(payload).encode()
    signature = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    assert verify_push(body, "42", signature, "repository.push", "evt") == {"repo_id": "repo-1", "after_sha": "a"*40}
    with pytest.raises(HTTPException) as exc:
        verify_push(body, "42", "0"*64, "repository.push", "evt")
    assert exc.value.status_code == 401
    payload["is_default_branch_updated"] = False
    body = json.dumps(payload).encode()
    signature = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    assert verify_push(body, "42", signature, "repository.push", "evt") is None


def test_webhook_endpoint_queues_only_signed_public_repo(monkeypatch):
    from repohealth.api import main
    from repohealth.worker.tasks import analyze_repo

    key = "secret-key-for-sourcecraft-webhook-123"
    monkeypatch.setenv("SOURCECRAFT_WEBHOOK_KEYS", json.dumps({"42": key}))
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(m.Repository(id="repo-1", org_slug="team", slug="app", web_url="https://sourcecraft.dev/team/app",
                                 visibility="public", is_active=True, seen_at=datetime.now(UTC)))
        session.commit()

    def db_override():
        with Session(engine) as session:
            yield session

    sent = []
    monkeypatch.setattr(main, "verify_public_repo", lambda _session, _repo: None)
    monkeypatch.setattr(analyze_repo, "send", lambda *args: sent.append(args))
    main.app.dependency_overrides[main.db] = db_override
    try:
        payload = {"header": {"type": "repository.push", "id": "evt", "repository_id": "repo-1"},
                   "repository": {"id": "repo-1", "default_branch": "main"},
                   "ref_update": {"ref": "refs/heads/main", "after_sha": "a"*40},
                   "is_default_branch_updated": True}
        body = json.dumps(payload).encode()
        headers = {"X-Src-Webhook-ID": "42", "X-Src-Event": "repository.push", "X-Src-Event-ID": "evt",
                   "X-Src-Signature": hmac.new(key.encode(), body, hashlib.sha256).hexdigest()}
        with TestClient(main.app) as client:
            assert client.post("/api/v1/webhooks/sourcecraft", content=body, headers=headers).json()["status"] == "queued"
            assert sent == [("team", "app", "webhook")]
            with Session(engine) as session:
                assert session.get(m.WebhookPush, "repo-1").after_sha == "a" * 40
            headers["X-Src-Signature"] = "0" * 64
            assert client.post("/api/v1/webhooks/sourcecraft", content=body, headers=headers).status_code == 401
    finally:
        main.app.dependency_overrides.clear()


def test_pending_push_recovers_after_existing_run(monkeypatch):
    from repohealth import webhooks
    from repohealth.worker.tasks import analyze_repo

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(m.Repository(id="repo-1", org_slug="team", slug="app", web_url="https://sourcecraft.dev/team/app",
                                 visibility="public", is_active=True))
        session.add(m.WebhookPush(repo_id="repo-1", after_sha="b" * 40))
        session.add(m.AnalysisClaim(repo_id="repo-1", queue_name="default", status="running",
                                    expires_at=datetime.now(UTC) + timedelta(hours=1)))
        session.commit()

    @contextmanager
    def test_scope():
        with Session(engine, expire_on_commit=False) as session:
            yield session
            session.commit()

    sent = []
    monkeypatch.setattr(webhooks, "session_scope", test_scope)
    monkeypatch.setattr(analyze_repo, "send", lambda *args: sent.append(args))
    assert recover_webhook_pushes() == 0
    with Session(engine) as session:
        session.delete(session.get(m.AnalysisClaim, "repo-1"))
        session.commit()
    assert recover_webhook_pushes() == 1
    assert sent == [("team", "app", "webhook")]
