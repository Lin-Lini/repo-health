"""Акторы очередей. Очереди: default (обычные репо), heavy (крупные), user (запросы пользователей, приоритет)."""
from __future__ import annotations

import dramatiq

from repohealth.logging import get_logger
from repohealth.worker.broker import setup_broker

setup_broker()
log = get_logger(__name__)


@dramatiq.actor(queue_name="default", max_retries=0, time_limit=45 * 60 * 1000)
def analyze_repo(org: str, slug: str, trigger: str = "schedule", requested_by: str | None = None, force_full: bool = False) -> None:
    from repohealth.pipeline import analyze_repository
    from repohealth.queueing import fail_claim_by_name, finish_claim, start_claim_by_name

    reserved = requested_by is None and trigger in {"schedule", "screening", "manual", "webhook"}
    if reserved and not start_claim_by_name(org, slug):
        return

    try:
        outcome = analyze_repository(org, slug, trigger=trigger, requested_by=requested_by, force_full=force_full)
    except Exception:
        if reserved:
            try:
                fail_claim_by_name(org, slug)
            except Exception:  # noqa: BLE001
                log.exception("analysis.claim_cleanup_failed", repo=f"{org}/{slug}")
        raise
    if reserved:
        finish_claim(outcome.repo_id, outcome.status, outcome.total)


@dramatiq.actor(queue_name="heavy", max_retries=0, time_limit=90 * 60 * 1000)
def analyze_repo_heavy(org: str, slug: str, trigger: str = "schedule") -> None:
    from repohealth.pipeline import analyze_repository
    from repohealth.queueing import fail_claim_by_name, finish_claim, start_claim_by_name

    reserved = trigger in {"schedule", "screening", "manual", "webhook"}
    if reserved and not start_claim_by_name(org, slug):
        return

    try:
        outcome = analyze_repository(org, slug, trigger=trigger, force_full=True)
    except Exception:
        if reserved:
            try:
                fail_claim_by_name(org, slug)
            except Exception:  # noqa: BLE001
                log.exception("analysis.claim_cleanup_failed", repo=f"{org}/{slug}")
        raise
    if reserved:
        finish_claim(outcome.repo_id, outcome.status, outcome.total)


@dramatiq.actor(queue_name="user", max_retries=0, time_limit=45 * 60 * 1000, priority=0)
def analyze_repo_for_user(org: str, slug: str, user_id: str, token_ref: str | None = None) -> None:
    """Анализ по запросу пользователя. Токен пользователя расшифровывается здесь, в память, и нигде не логируется."""
    from repohealth.db import models as m
    from repohealth.db.session import session_scope
    from repohealth.pipeline import analyze_repository

    token = None
    if token_ref:
        from repohealth.api.security import load_user_token

        token = load_user_token(token_ref)
    outcome = analyze_repository(org, slug, trigger="user", requested_by=user_id, force_full=True, token=token)
    with session_scope() as session:
        repo = session.get(m.Repository, outcome.repo_id)
        if repo is not None:
            session.merge(m.PrivateAnalysis(run_id=outcome.run_id, user_id=user_id, repo_id=outcome.repo_id))


@dramatiq.actor(queue_name="default", max_retries=0, time_limit=60 * 60 * 1000)
def discover_catalog_task(limit: int | None = None) -> None:
    from repohealth.pipeline import discover_catalog

    # Discovery updates catalog metadata; bounded screening/scheduler dispatch analysis.
    discover_catalog(limit=limit)


@dramatiq.actor(queue_name="default", max_retries=0, time_limit=30 * 60 * 1000)
def screen_catalog_task(limit: int = 200, per_tier: int = 40, min_confidence: float = 0.6) -> None:
    from repohealth.db.session import session_scope
    from repohealth.screening import enqueue_screening

    with session_scope() as session:
        enqueue_screening(
            session,
            enqueue=lambda org, slug: analyze_repo.send(org, slug, "screening"),
            enqueue_heavy=lambda org, slug: analyze_repo_heavy.send(org, slug, "screening"),
            limit=limit,
            per_tier=per_tier,
            min_confidence=min_confidence,
        )
