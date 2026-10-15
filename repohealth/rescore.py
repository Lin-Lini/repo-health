"""Пересчёт Score по сохранённым снапшотам: смена методики не требует повторного сбора данных."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.history import record_point
from repohealth.logging import get_logger
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import Snapshot

log = get_logger(__name__)


def _latest_snapshot(session: Any, repo: m.Repository) -> m.Snapshot | None:
    return session.scalar(
        select(m.Snapshot).join(m.AnalysisRun, m.Snapshot.run_id == m.AnalysisRun.id)
        .where(m.Snapshot.repo_id == repo.id, m.AnalysisRun.requested_by.is_(None))
        .order_by(m.Snapshot.collected_at.desc()).limit(1)
    )


def _persist_score(session: Any, repo: m.Repository, snap_row: m.Snapshot) -> m.Score:
    """Persist a recalculated score. Callers lock the repository row before invoking this."""
    snapshot = Snapshot.model_validate(snap_row.data)
    # Align the stored change detector with the current snapshot hash contract.
    # This is metadata migration; the immutable collected facts are untouched.
    snap_row.content_hash = snapshot.content_hash()
    result = score_snapshot(snapshot)
    score_row = m.Score(repo_id=repo.id, snapshot_id=snap_row.id, **result.as_row())
    session.add(score_row)
    session.flush()
    for rec in result.recommendations:
        session.add(m.Recommendation(score_id=score_row.id, **rec))
    repo.current_score_id, repo.current_total, repo.current_confidence, repo.current_categories = score_row.id, score_row.total, score_row.confidence, score_row.categories
    repo.current_snapshot_hash = snap_row.content_hash
    record_point(session, repo, score_row)
    return score_row


def rescore_repo(org: str, slug: str) -> dict[str, Any]:
    with session_scope() as session:
        repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug).with_for_update())
        if not repo or repo.visibility != "public":
            return {"error": "repository not found"}
        snap = _latest_snapshot(session, repo)
        if not snap:
            return {"error": "no snapshot"}
        try:
            with session.begin_nested():
                score = _persist_score(session, repo, snap)
        except Exception as exc:  # noqa: BLE001
            log.exception("rescore.repo_failed", repo=f"{org}/{slug}")
            return {"repo": f"{org}/{slug}", "error": f"{type(exc).__name__}: {exc}"}
        return {"repo": f"{org}/{slug}", "total": score.total, "confidence": score.confidence, "categories": {k: v["score"] for k, v in score.categories.items()}}


def rescore_all(batch: int = 200) -> dict[str, int]:
    counts = {"scored": 0, "skipped": 0, "failed": 0}
    with session_scope() as session:
        ids = session.scalars(select(m.Repository.id).where(
            m.Repository.visibility == "public", m.Repository.current_snapshot_hash.is_not(None)
        )).all()
    for i in range(0, len(ids), batch):
        with session_scope() as session:
            for rid in ids[i:i + batch]:
                repo = session.scalar(select(m.Repository).where(m.Repository.id == rid).with_for_update())
                if not repo:
                    counts["skipped"] += 1
                    continue
                snap = _latest_snapshot(session, repo)
                if not snap:
                    counts["skipped"] += 1
                    continue
                try:
                    with session.begin_nested():
                        _persist_score(session, repo, snap)
                    counts["scored"] += 1
                except Exception:  # noqa: BLE001
                    log.exception("rescore.failed", repo=f"{repo.org_slug}/{repo.slug}")
                    counts["failed"] += 1
    log.info("rescore.done", **counts)
    return counts


def score_from_db(org: str, slug: str) -> dict[str, Any]:
    with session_scope() as session:
        repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug))
        snap = _latest_snapshot(session, repo) if repo else None
        if not snap:
            return {"error": "no snapshot"}
        result = score_snapshot(Snapshot.model_validate(snap.data))
        row = result.as_row()
        return {"total": row["total"], "confidence": row["confidence"], "flags": row["flags"], "categories": row["categories"],
                "formula": row["explanation"]["formula"], "strengths": row["strengths"], "weaknesses": row["weaknesses"], "no_data": row["explanation"]["no_data"],
                "raw": row["explanation"]["raw"], "recommendations": result.recommendations}
