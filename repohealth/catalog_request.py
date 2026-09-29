"""Add a missing public repository to the automatic catalog without a user's PAT."""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from repohealth.collectors.repo_meta import parse_repo
from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.pipeline import _upsert_repository
from repohealth.public_visibility import verify_public_repo
from repohealth.queueing import claim, mark_dispatched, pending_count
from repohealth.runtime_settings import sourcecraft_service_token
from repohealth.screening import is_heavy
from repohealth.sourcecraft.client import ApiError, SourceCraftClient

REF_PART = re.compile(r"^[\w.-]{1,300}$", re.UNICODE)
MAX_REQUESTS_PER_HOUR = 5


class CatalogRequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def parse_ref(value: str) -> tuple[str, str]:
    text = value.strip()
    if text.startswith("https://"):
        try:
            parsed = urlsplit(text)
            invalid_authority = parsed.hostname not in {"sourcecraft.dev", "git.sourcecraft.dev"} or bool(
                parsed.username or parsed.password or parsed.port)
        except ValueError:
            raise CatalogRequestError(400, "нужна ссылка на репозиторий SourceCraft") from None
        if invalid_authority:
            raise CatalogRequestError(400, "нужна ссылка на репозиторий SourceCraft")
        if parsed.query or parsed.fragment or "%" in parsed.path:
            raise CatalogRequestError(400, "ссылка должна вести на страницу репозитория")
        text = parsed.path.strip("/")
    parts = text.split("/")
    if len(parts) != 2 or any(not REF_PART.fullmatch(part) or part in {".", ".."} for part in parts):
        raise CatalogRequestError(400, "укажите org/slug или ссылку на репозиторий SourceCraft")
    return parts[0], parts[1]


def request_public_repository(session: Session, ref: str, actor: str) -> dict:
    """Verify a repo with the service identity, index it, and queue bounded screening."""
    from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

    org, slug = parse_ref(ref)
    existing = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug,
        m.Repository.is_active.is_(True), m.Repository.visibility == "public"))
    if existing is not None:
        try:
            verify_public_repo(session, existing)
        except HTTPException as exc:
            raise CatalogRequestError(exc.status_code, str(exc.detail)) from None
        return {"status": "already_indexed", "org": org, "slug": slug}

    settings = get_settings()
    token = sourcecraft_service_token(session=session, settings=settings)
    if not token:
        raise CatalogRequestError(503, "автоматическое добавление временно недоступно")
    now = datetime.now(UTC)
    actor_hash = hmac.new(settings.session_secret.encode(), actor.encode(), hashlib.sha256).hexdigest()
    attempts = session.scalar(select(func.count()).select_from(m.CatalogRequest).where(
        m.CatalogRequest.actor_hash == actor_hash, m.CatalogRequest.created_at > now - timedelta(hours=1))) or 0
    if attempts >= MAX_REQUESTS_PER_HOUR:
        raise CatalogRequestError(429, "лимит запросов исчерпан; повторите через час")
    session.add(m.CatalogRequest(actor_hash=actor_hash, created_at=now))
    session.commit()

    try:
        with SourceCraftClient(token, settings.sc_api_base, settings.sc_rate_limit_rps,
                               getattr(settings, "sc_timeout_s", 60.0), getattr(settings, "sc_max_retries", 6),
                               None, getattr(settings, "redis_url", None)) as client:
            raw = client.repo(org, slug)
    except ApiError as exc:
        if exc.status in {403, 404}:
            raise CatalogRequestError(404, "публичный репозиторий не найден") from None
        raise CatalogRequestError(502, "SourceCraft временно недоступен") from None
    if raw.get("visibility") != "public":
        raise CatalogRequestError(404, "публичный репозиторий не найден")
    meta = parse_repo(raw)
    if meta.org != org or meta.slug != slug:
        raise CatalogRequestError(404, "публичный репозиторий не найден")
    repo = _upsert_repository(session, meta)
    session.merge(m.CatalogPin(repo_id=repo.id, verified_at=datetime.now(UTC)))
    session.commit()
    if meta.is_empty:
        return {"status": "indexed", "org": org, "slug": slug}

    queue = "heavy" if is_heavy(meta) else "default"
    capacity = settings.max_pending_heavy if queue == "heavy" else settings.max_pending_default
    if pending_count(session, queue) >= capacity or not claim(session, repo.id, queue, trigger="screening"):
        return {"status": "indexed", "org": org, "slug": slug}
    session.commit()
    try:
        (analyze_repo_heavy if queue == "heavy" else analyze_repo).send(org, slug, "screening")
        mark_dispatched(session, repo.id)
        session.commit()
    except Exception:
        session.rollback()
        return {"status": "queued", "org": org, "slug": slug}
    return {"status": "queued", "org": org, "slug": slug}
