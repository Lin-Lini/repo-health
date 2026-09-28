"""Database reservations keep scheduled public analysis bounded and deduplicated."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.db.session import session_scope

CLAIM_TTL = timedelta(hours=8)  # broker age limit (6h) plus maximum heavy run (90m)
PARTIAL_RETRY = timedelta(hours=6)
FAILED_RETRY = timedelta(hours=1)


def active_claim_filter(now: datetime | None = None):
    """SQL expression: no active pending reservation or retry cooldown."""
    at = now or datetime.now(UTC)
    return ~select(m.AnalysisClaim.repo_id).where(
        m.AnalysisClaim.repo_id == m.Repository.id,
        m.AnalysisClaim.expires_at > at,
    ).exists()


def pending_count(session: Session, queue_name: str | None = None, now: datetime | None = None) -> int:
    stmt = select(func.count()).select_from(m.AnalysisClaim).where(
        m.AnalysisClaim.status == "pending", m.AnalysisClaim.expires_at > (now or datetime.now(UTC)),
    )
    if queue_name:
        stmt = stmt.where(m.AnalysisClaim.queue_name == queue_name)
    return session.scalar(stmt) or 0


def claim(session: Session, repo_id: str, queue_name: str, now: datetime | None = None) -> bool:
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
        return changed == 1
    try:
        with session.begin_nested():
            session.add(m.AnalysisClaim(repo_id=repo_id, queue_name=queue_name, status="pending", expires_at=expires))
            session.flush()
    except IntegrityError:
        return False
    return True


def unclaim(session: Session, repo_id: str) -> None:
    session.execute(delete(m.AnalysisClaim).where(m.AnalysisClaim.repo_id == repo_id))


def finish_claim(repo_id: str, status: str, total: float | None) -> None:
    """Free a successful slot; delay retries when input data or analysis failed."""
    with session_scope() as session:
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
