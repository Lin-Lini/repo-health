"""Verify SourceCraft push events before dispatching one public repository."""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.db.session import session_scope


def already_analyzed_push(session: Session, repo: m.Repository, after_sha: str) -> bool:
    if not repo.current_score_id:
        return False
    score = session.get(m.Score, repo.current_score_id)
    snapshot = session.get(m.Snapshot, score.snapshot_id) if score else None
    observed_sha = ((snapshot.data or {}).get("meta") or {}).get("head_sha") if snapshot else None
    return isinstance(observed_sha, str) and observed_sha.lower() == after_sha.lower()


def recover_webhook_pushes(limit: int = 100) -> int:
    """Retry signed pushes left behind by an in-flight run or process restart."""
    from repohealth.queueing import claim, mark_dispatched
    from repohealth.screening import is_heavy
    from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

    dispatched = 0
    with session_scope() as session:
        pushes = session.scalars(select(m.WebhookPush).order_by(m.WebhookPush.received_at).limit(limit)).all()
        for push in pushes:
            repo = session.get(m.Repository, push.repo_id)
            if repo is None or repo.visibility != "public" or not repo.is_active or already_analyzed_push(session, repo, push.after_sha):
                session.delete(push)
                continue
            heavy = is_heavy(repo)
            if not claim(session, repo.id, "heavy" if heavy else "default", trigger="webhook"):
                push.received_at = datetime.now(UTC)  # Rotate busy entries so later repos get a turn.
                continue
            session.commit()  # Reservation and pending SHA survive broker failure.
            try:
                (analyze_repo_heavy if heavy else analyze_repo).send(repo.org_slug, repo.slug, "webhook")
                mark_dispatched(session, repo.id)
                session.commit()
                dispatched += 1
            except Exception:  # noqa: BLE001
                session.rollback()  # recover_dispatches will replay its durable reservation.
    return dispatched


def verify_push(body: bytes, webhook_id: str | None, signature: str | None,
                event: str | None, event_id: str | None) -> dict | None:
    if len(body) > 1_000_000:
        raise HTTPException(413, "событие слишком велико")
    try:
        configured = json.loads(get_settings().sourcecraft_webhook_keys)
    except (TypeError, ValueError):
        raise HTTPException(503, "ключи вебхуков настроены неверно") from None
    if not isinstance(configured, dict) or not configured:
        raise HTTPException(503, "вебхуки не настроены")
    key = configured.get(webhook_id) if isinstance(webhook_id, str) else None
    if not isinstance(key, str) or len(key) < 24 or not isinstance(signature, str):
        raise HTTPException(401, "неверная подпись вебхука")
    digest = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    if len(signature) != 64 or not hmac.compare_digest(digest, signature.lower()):
        raise HTTPException(401, "неверная подпись вебхука")
    if event != "repository.push":
        return None
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(400, "неверное тело вебхука") from None
    if not isinstance(payload, dict):
        raise HTTPException(400, "неверное тело вебхука")
    header = payload.get("header") or {}
    repo = payload.get("repository") or {}
    update = payload.get("ref_update") or {}
    if not all(isinstance(part, dict) for part in (header, repo, update)):
        raise HTTPException(400, "неверное тело вебхука")
    if header.get("type") != "repository.push" or (event_id and header.get("id") != event_id):
        raise HTTPException(400, "тип или ID события не совпадает")
    if not payload.get("is_default_branch_updated"):
        return None
    default_ref = payload.get("default_branch") or f"refs/heads/{repo.get('default_branch', '')}"
    after_sha = update.get("after_sha")
    if (update.get("ref") != default_ref or not isinstance(after_sha, str) or
            len(after_sha) != 40 or set(after_sha.lower()) == {"0"}):
        return None
    repo_id = repo.get("id")
    if not isinstance(repo_id, str) or header.get("repository_id") != repo_id:
        raise HTTPException(400, "ID репозитория не совпадает")
    return {"repo_id": repo_id, "after_sha": after_sha}
