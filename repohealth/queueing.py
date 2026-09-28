"""Database reservations keep scheduled public analysis bounded and deduplicated."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.logging import get_logger

CLAIM_TTL = timedelta(hours=8)  # broker age limit (6h) plus maximum heavy run (90m)
PARTIAL_RETRY = timedelta(hours=6)
FAILED_RETRY = timedelta(hours=1)
RUNNING_LEASE = {"default": timedelta(minutes=60), "heavy": timedelta(minutes=110)}
log = get_logger(__name__)


def active_claim_filter(now: datetime | None = None):
    """SQL expression: no active pending reservation or retry cooldown."""
    at = now or datetime.now(UTC)
    return ~select(m.AnalysisClaim.repo_id).where(
        m.AnalysisClaim.repo_id == m.Repository.id,
        m.AnalysisClaim.expires_at > at,
    ).exists()


def pending_count(session: Session, queue_name: str | None = None, now: datetime | None = None) -> int:
    stmt = select(func.count()).select_from(m.AnalysisClaim).where(
        m.AnalysisClaim.status.in_(["pending", "dispatched", "running"]),
        m.AnalysisClaim.expires_at > (now or datetime.now(UTC)),
    )
    if queue_name:
        stmt = stmt.where(m.AnalysisClaim.queue_name == queue_name)
    return session.scalar(stmt) or 0


def claim(session: Session, repo_id: str, queue_name: str, now: datetime | None = None,
          *, trigger: str = "schedule", force_full: bool = False) -> bool:
    """Reserve one repo atomically, including when another scheduler races us."""
    at = now or datetime.now(UTC)
    expires = at + CLAIM_TTL
    current = session.get(m.AnalysisClaim, repo_id)
    if current is not None:
        current_expiry = current.expires_at.replace(tzinfo=UTC) if current.expires_at.tzinfo is None else current.expires_at
        if current_expiry > at:
            return False
        changed = session.execute(update(m.AnalysisClaim).where(
            m.AnalysisClaim.repo_id == repo_id, m.AnalysisClaim.expires_at <= at,
        ).values(queue_name=queue_name, status="pending", expires_at=expires)).rowcount
        session.expire(current)
        if changed != 1:
            return False
        dispatch = session.get(m.AnalysisDispatch, repo_id)
        if dispatch is None:
            session.add(m.AnalysisDispatch(repo_id=repo_id, trigger=trigger, force_full=force_full))
        else:
            dispatch.trigger, dispatch.force_full = trigger, force_full
            dispatch.sent_at, dispatch.started_at, dispatch.next_attempt_at, dispatch.attempts = None, None, None, 0
        return True
    try:
        with session.begin_nested():
            session.add(m.AnalysisClaim(repo_id=repo_id, queue_name=queue_name, status="pending", expires_at=expires))
            session.flush()
    except IntegrityError:
        return False
    session.add(m.AnalysisDispatch(repo_id=repo_id, trigger=trigger, force_full=force_full))
    return True


def mark_dispatched(session: Session, repo_id: str, now: datetime | None = None) -> None:
    """Record successful broker delivery without reverting a worker's running state."""
    dispatch = session.get(m.AnalysisDispatch, repo_id)
    if dispatch is None:
        return
    at = now or datetime.now(UTC)
    attempts = (dispatch.attempts or 0) + 1
    updated = session.execute(update(m.AnalysisDispatch).where(
        m.AnalysisDispatch.repo_id == repo_id,
    ).values(sent_at=at, attempts=attempts, next_attempt_at=at + _retry_delay(attempts))
        .execution_options(synchronize_session=False)).rowcount
    if updated != 1:
        return  # The worker may have finished and deleted the reservation during broker.send().
    session.execute(update(m.AnalysisClaim).where(
        m.AnalysisClaim.repo_id == repo_id, m.AnalysisClaim.status == "pending",
    ).values(status="dispatched"))


def start_claim_by_name(org: str, slug: str) -> bool:
    """Only one broker copy may run a public analysis for this reservation."""
    with session_scope() as session:
        at = datetime.now(UTC)
        repo_id = session.scalar(select(m.Repository.id).where(
            m.Repository.org_slug == org, m.Repository.slug == slug,
            m.Repository.is_active.is_(True), m.Repository.visibility == "public",
        ))
        if repo_id is None:
            return False
        changed = session.execute(update(m.AnalysisClaim).where(
            m.AnalysisClaim.repo_id == repo_id,
            m.AnalysisClaim.status.in_(["pending", "dispatched"]),
            m.AnalysisClaim.expires_at > at,
        ).values(status="running")).rowcount == 1
        if changed:
            session.execute(update(m.AnalysisDispatch).where(m.AnalysisDispatch.repo_id == repo_id)
                .values(started_at=at))
        return changed


def _retry_delay(attempts: int) -> timedelta:
    return timedelta(minutes=min(120, 10 * 2 ** max(0, min(attempts - 1, 4))))


def recover_dispatches(
    send_default: Callable[..., Any] | None = None,
    send_heavy: Callable[..., Any] | None = None,
    *,
    limit: int = 100,
    now: datetime | None = None,
) -> int:
    """Replay delivery records after a process crash or volatile Redis data loss."""
    if send_default is None or send_heavy is None:
        from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

        send_default = send_default or analyze_repo.send
        send_heavy = send_heavy or analyze_repo_heavy.send
    at = now or datetime.now(UTC)
    delivered = 0
    with session_scope() as session:
        running = session.execute(select(m.AnalysisDispatch, m.AnalysisClaim)
            .join(m.AnalysisClaim, m.AnalysisClaim.repo_id == m.AnalysisDispatch.repo_id)
            .where(m.AnalysisClaim.status == "running", m.AnalysisClaim.expires_at > at)
            .with_for_update(of=m.AnalysisDispatch, skip_locked=True)).all()
        for dispatch, reservation in running:
            started = dispatch.started_at
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            lease = RUNNING_LEASE.get(reservation.queue_name, RUNNING_LEASE["default"])
            if started is None or started + lease <= at:
                session.execute(update(m.AnalysisClaim).where(
                    m.AnalysisClaim.repo_id == reservation.repo_id, m.AnalysisClaim.status == "running",
                ).values(status="pending"))
                dispatch.started_at = None
                dispatch.next_attempt_at = None
                log.warning("queueing.stale_running_requeued", repo_id=reservation.repo_id)
        session.flush()
        rows = session.execute(select(m.AnalysisDispatch, m.AnalysisClaim, m.Repository)
            .join(m.AnalysisClaim, m.AnalysisClaim.repo_id == m.AnalysisDispatch.repo_id)
            .join(m.Repository, m.Repository.id == m.AnalysisDispatch.repo_id)
            .where(m.AnalysisClaim.status.in_(["pending", "dispatched"]),
                   m.AnalysisClaim.expires_at > at, m.Repository.is_active.is_(True),
                   m.Repository.visibility == "public",
                   or_(m.AnalysisDispatch.next_attempt_at.is_(None), m.AnalysisDispatch.next_attempt_at <= at))
            .order_by(m.AnalysisDispatch.next_attempt_at.asc().nullsfirst())
            .limit(limit).with_for_update(of=m.AnalysisDispatch, skip_locked=True)).all()
        for dispatch, reservation, repo in rows:
            try:
                if reservation.queue_name == "heavy":
                    send_heavy(repo.org_slug, repo.slug, dispatch.trigger)
                elif dispatch.force_full:
                    send_default(repo.org_slug, repo.slug, dispatch.trigger, None, True)
                else:
                    send_default(repo.org_slug, repo.slug, dispatch.trigger)
            except Exception:  # noqa: BLE001
                dispatch.attempts += 1
                dispatch.next_attempt_at = at + _retry_delay(dispatch.attempts)
                log.exception("queueing.recovery_send_failed", repo=f"{repo.org_slug}/{repo.slug}")
                continue
            mark_dispatched(session, repo.id, at)
            delivered += 1
    return delivered


def unclaim(session: Session, repo_id: str) -> None:
    session.execute(delete(m.AnalysisDispatch).where(m.AnalysisDispatch.repo_id == repo_id))
    session.execute(delete(m.AnalysisClaim).where(m.AnalysisClaim.repo_id == repo_id))


def finish_claim(repo_id: str, status: str, total: float | None) -> None:
    """Free a successful slot; delay retries when input data or analysis failed."""
    with session_scope() as session:
        session.execute(delete(m.AnalysisDispatch).where(m.AnalysisDispatch.repo_id == repo_id))
        row = session.get(m.AnalysisClaim, repo_id)
        if row is None:
            return
        if status == "done" and total is not None:
            session.delete(row)
        else:
            row.status = "cooldown"
            row.expires_at = datetime.now(UTC) + (FAILED_RETRY if status == "failed" else PARTIAL_RETRY)


def fail_claim_by_name(org: str, slug: str) -> None:
    """Release a reservation after an exception before an analysis run exists."""
    with session_scope() as session:
        repo_id = session.scalar(select(m.Repository.id).where(
            m.Repository.org_slug == org, m.Repository.slug == slug,
        ))
    if repo_id:
        finish_claim(repo_id, "failed", None)
