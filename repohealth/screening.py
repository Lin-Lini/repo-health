"""Screening layer: fair catalog coverage before deep ranking claims.

Discovery answers "what exists"; screening answers "what should be analyzed next".
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.logging import get_logger
from repohealth.public_visibility import public_scope
from repohealth.queueing import active_claim_filter, claim, mark_dispatched, pending_count
from repohealth.snapshot.models import RepoMeta

log = get_logger(__name__)

TIERS = ("hot", "warm", "cold", "no_signal")
SCREENING_RECHECK_INTERVAL = timedelta(days=7)


def _pct(part: int | float | None, total: int | float | None) -> float:
    return round(float(part or 0) / float(total) * 100, 1) if total else 0.0


def _needs_screening(min_confidence: float):
    return or_(
        m.Repository.current_total.is_(None),
        m.Repository.current_confidence.is_(None),
        m.Repository.current_confidence < min_confidence,
        m.Repository.last_run_status.in_(["failed", "partial"]),
        and_(m.Repository.last_analyzed_at.is_not(None), m.Repository.last_updated > m.Repository.last_analyzed_at),
    )


def _candidate_order(stmt: Select[tuple[m.Repository]]) -> Select[tuple[m.Repository]]:
    return stmt.order_by(
        m.Repository.last_analyzed_at.asc().nullsfirst(),
        m.Repository.has_signals.desc(),
        m.Repository.rating_value.desc(),
        m.Repository.last_updated.desc().nullslast(),
    )


def is_heavy(repo: m.Repository | RepoMeta) -> bool:
    counters = repo.counters or {}
    return (int(counters.get("branches") or 0) >= 100
            or int(counters.get("files") or 0) >= 10_000
            or int(counters.get("commits") or 0) >= 20_000
            or int(counters.get("size_bytes") or 0) >= 500 * 1024 * 1024)


def screening_summary(session: Session, min_confidence: float = 0.6) -> dict[str, Any]:
    """Current catalog coverage and remaining screening surface."""
    base = list(public_scope(session))
    total = session.scalar(select(func.count()).select_from(m.Repository).where(*base)) or 0
    scored = session.scalar(select(func.count()).select_from(m.Repository).where(*base, m.Repository.current_total.is_not(None))) or 0
    unanalyzed = session.scalar(select(func.count()).select_from(m.Repository).where(*base, m.Repository.last_analyzed_at.is_(None))) or 0
    needs = session.scalar(select(func.count()).select_from(m.Repository).where(*base, m.Repository.is_empty.is_(False), _needs_screening(min_confidence))) or 0
    pending_default = pending_count(session, "default")
    pending_heavy = pending_count(session, "heavy")

    by_tier = []
    tier_rows = dict(session.execute(select(m.Repository.tier, func.count()).where(*base).group_by(m.Repository.tier)).all())
    tier_scored = dict(session.execute(select(m.Repository.tier, func.count()).where(*base, m.Repository.current_total.is_not(None)).group_by(m.Repository.tier)).all())
    tier_needs = dict(session.execute(
        select(m.Repository.tier, func.count()).where(*base, m.Repository.is_empty.is_(False), _needs_screening(min_confidence)).group_by(m.Repository.tier)
    ).all())
    for tier, count in sorted(tier_rows.items(), key=lambda row: (TIERS.index(row[0]) if row[0] in TIERS else 99, row[0] or "")):
        by_tier.append({
            "tier": tier,
            "total": count,
            "scored": tier_scored.get(tier, 0),
            "needs_screening": tier_needs.get(tier, 0),
            "coverage_pct": _pct(tier_scored.get(tier, 0), count),
        })

    by_language = [
        {
            "language": lang or "none",
            "total": count,
            "scored": scored_count,
            "coverage_pct": _pct(scored_count, count),
        }
        for lang, count, scored_count in session.execute(
            select(
                m.Repository.language,
                func.count(),
                func.count(m.Repository.current_total),
            )
            .where(*base)
            .group_by(m.Repository.language)
            .order_by(func.count().desc())
            .limit(12)
        )
    ]

    return {
        "total": total,
        "scored": scored,
        "unanalyzed": unanalyzed,
        "needs_screening": needs,
        "pending_default": pending_default,
        "pending_heavy": pending_heavy,
        "coverage_pct": _pct(scored, total),
        "min_confidence": min_confidence,
        "by_tier": by_tier,
        "by_language": by_language,
    }


def select_screening_candidates(session: Session, limit: int = 200, per_tier: int = 40, min_confidence: float = 0.6) -> list[m.Repository]:
    """Balanced next candidates: first cover gaps, then low-confidence/partial analyses."""
    if limit <= 0:
        return []
    per_tier = max(1, per_tier)
    now = datetime.now(UTC)
    base = [
        m.Repository.is_active.is_(True),
        m.Repository.visibility == "public",
        m.Repository.is_empty.is_(False),
        _needs_screening(min_confidence),
        active_claim_filter(now),
        # A complete run with sparse evidence does not gain evidence if retried
        # five minutes later. The tier scheduler still refreshes it normally.
        or_(m.Repository.last_analyzed_at.is_(None),
            m.Repository.last_run_status.in_(["failed", "partial"]),
            m.Repository.last_analyzed_at < now - SCREENING_RECHECK_INTERVAL,
            m.Repository.last_updated > m.Repository.last_analyzed_at),
    ]
    seen: set[str] = set()
    by_tier: dict[str, list[m.Repository]] = {tier: [] for tier in TIERS}
    for tier in TIERS:
        changed_scored = and_(m.Repository.current_total.is_not(None), m.Repository.last_analyzed_at.is_not(None),
                              m.Repository.last_updated > m.Repository.last_analyzed_at)
        priority = session.scalars(_candidate_order(select(m.Repository).where(*base, m.Repository.tier == tier,
            changed_scored)).limit(max(1, per_tier // 3))).all()
        rows = priority + session.scalars(_candidate_order(select(m.Repository).where(*base, m.Repository.tier == tier))
            .limit(per_tier * 2)).all()
        for row in rows:
            if row.id not in seen:
                seen.add(row.id)
                by_tier[tier].append(row)
            if len(by_tier[tier]) >= per_tier:
                break

    # The queue can hold fewer jobs than the candidate batch. Interleave tiers
    # so its first free slots also reach warm, cold and no-signal repositories.
    candidates = [by_tier[tier][offset] for offset in range(per_tier) for tier in TIERS
                  if offset < len(by_tier[tier])][:limit]

    if len(candidates) < limit:
        rows = session.scalars(_candidate_order(select(m.Repository).where(*base)).limit(limit * 2)).all()
        for row in rows:
            if row.id not in seen:
                seen.add(row.id)
                candidates.append(row)
            if len(candidates) >= limit:
                break
    return candidates


def enqueue_screening(
    session: Session,
    enqueue: Callable[[str, str], Any],
    enqueue_heavy: Callable[[str, str], Any] | None = None,
    *,
    limit: int = 200,
    per_tier: int = 40,
    min_confidence: float = 0.6,
    dry_run: bool = False,
) -> dict[str, Any]:
    candidates = select_screening_candidates(session, limit=limit, per_tier=per_tier, min_confidence=min_confidence)
    counts: dict[str, Any] = {"selected": len(candidates), "enqueued": 0, "heavy": 0,
                              "by_tier": {}, "enqueued_by_tier": {}, "repositories": []}
    settings = get_settings()
    pending = {"default": pending_count(session, "default"), "heavy": pending_count(session, "heavy")}
    capacities = {"default": settings.max_pending_default, "heavy": settings.max_pending_heavy}
    for repo in candidates:
        tier_counts = counts["by_tier"]
        tier_counts[repo.tier] = tier_counts.get(repo.tier, 0) + 1
        counts["repositories"].append(repo.full_name if hasattr(repo, "full_name") else f"{repo.org_slug}/{repo.slug}")
        if dry_run:
            continue
        queue = "heavy" if is_heavy(repo) and enqueue_heavy is not None else "default"
        if pending[queue] >= capacities[queue] or not claim(session, repo.id, queue, trigger="screening"):
            continue
        session.commit()
        try:
            if queue == "heavy":
                enqueue_heavy(repo.org_slug, repo.slug)
                counts["heavy"] += 1
            else:
                enqueue(repo.org_slug, repo.slug)
            mark_dispatched(session, repo.id)
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            log.exception("screening.delivery_deferred", repo=f"{repo.org_slug}/{repo.slug}")
            pending[queue] += 1
            continue
        pending[queue] += 1
        counts["enqueued"] += 1
        enqueued_by_tier = counts["enqueued_by_tier"]
        enqueued_by_tier[repo.tier] = enqueued_by_tier.get(repo.tier, 0) + 1
    counts["pending_default"] = pending["default"]
    counts["pending_heavy"] = pending["heavy"]
    if not dry_run:
        log.info("screening.enqueued", selected=counts["selected"], enqueued=counts["enqueued"], heavy=counts["heavy"], by_tier=counts["enqueued_by_tier"])
    return counts
