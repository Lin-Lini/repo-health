"""Fail-closed publication checks for data collected from public repositories."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import false
from sqlalchemy.orm import Session

from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.runtime_settings import sourcecraft_service_token
from repohealth.sourcecraft.client import ApiError, SourceCraftClient


def _local_demo() -> bool:
    return urlsplit(get_settings().public_base_url).hostname in {"localhost", "127.0.0.1"}


def public_scope(session: Session) -> tuple:
    """Only recently seen catalog rows may enter public aggregate endpoints.

    Discovery runs every ``discovery_hours``. Two cycles allow a retry after a
    transient failure; an expired row disappears until SourceCraft confirms it.
    Only loopback demo mode may run without a service credential.
    """
    predicates = (m.Repository.is_active.is_(True), m.Repository.visibility == "public")
    token = sourcecraft_service_token(session=session)
    if not token and not _local_demo():
        return (*predicates, false())
    if token:
        cutoff = datetime.now(UTC) - timedelta(hours=max(2, get_settings().discovery_hours * 2))
        predicates += (m.Repository.seen_at >= cutoff,)
    return predicates


def verify_public_repo(session: Session, repo: m.Repository) -> None:
    """Recheck a specific public result immediately before disclosing it.

    The catalog is eventually consistent. A detail, comparison or badge must
    not disclose an old public score after SourceCraft revokes visibility.
    """
    if repo.visibility != "public" or not repo.is_active:
        raise HTTPException(404, "репозиторий не найден в публичном каталоге")
    token = sourcecraft_service_token(session=session)
    if not token:
        if _local_demo():
            return
        raise HTTPException(503, "служебный доступ SourceCraft не настроен")
    settings = get_settings()
    try:
        with SourceCraftClient(token, settings.sc_api_base, settings.sc_rate_limit_rps,
                               settings.sc_timeout_s, settings.sc_max_retries,
                               redis_url=settings.redis_url) as client:
            current = client.repo(repo.org_slug, repo.slug)
            if str(current.get("id")) == repo.id and current.get("visibility") == "public":
                # DiscoverRepositories includes only public organizations and
                # public projects. A repository's own visibility is insufficient.
                organization = client.organization(repo.org_slug)
                if organization.get("visibility") != "public":
                    current = None
                elif (current.get("project") or {}).get("slug"):
                    project = client.project(repo.org_slug, current["project"]["slug"])
                    if project.get("visibility") != "public":
                        current = None
    except ApiError as exc:
        if exc.status in (403, 404):
            current = None
        else:
            raise HTTPException(503, "не удалось проверить публичность репозитория") from exc
    if current is None or str(current.get("id")) != repo.id or current.get("visibility") != "public":
        repo.is_active = False
        repo.visibility = "private"
        repo.current_score_id = repo.current_snapshot_hash = None
        repo.current_total = repo.current_confidence = repo.current_categories = None
        session.commit()
        raise HTTPException(404, "репозиторий не найден в публичном каталоге")
