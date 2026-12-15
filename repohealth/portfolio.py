"""Public organization portfolio computed from existing scores and daily history."""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from repohealth.change_explain import explain_change
from repohealth.db import models as m
from repohealth.public_visibility import public_scope
from repohealth.ranking import eligible_score


def _decline(session: Session, repo: m.Repository, current: m.Score | None) -> dict | None:
    if current is None or current.total is None:
        return None
    after_snapshot = session.get(m.Snapshot, current.snapshot_id)
    if after_snapshot is None:
        return None
    public_before = select(m.Score).join(m.AnalysisRun, m.AnalysisRun.score_id == m.Score.id).where(
        m.Score.repo_id == repo.id, m.Score.id != current.id,
        m.AnalysisRun.requested_by.is_(None), m.AnalysisRun.status.in_(["done", "partial"]),
        m.Score.computed_at < current.computed_at)
    last = session.scalar(public_before.order_by(m.Score.computed_at.desc()).limit(1))
    if last is None or last.methodology_version != current.methodology_version:
        return None
    last_snapshot = session.get(m.Snapshot, last.snapshot_id)
    if last_snapshot and last_snapshot.content_hash == after_snapshot.content_hash and last.total != current.total:
        return None  # The latest movement was time-only, not a change in repository evidence.
    old = session.scalar(public_before.join(m.Snapshot, m.Snapshot.id == m.Score.snapshot_id)
                         .where(m.Snapshot.content_hash != after_snapshot.content_hash)
                         .order_by(m.Score.computed_at.desc()).limit(1))
    if old is None:
        return None
    before_snapshot = session.get(m.Snapshot, old.snapshot_id)
    if before_snapshot is None:
        return None
    change = explain_change(old, before_snapshot, [], current, after_snapshot, [])
    if change is None:
        return None
    if (change["cause"] == "evidence" and change["comparable"] and change["delta"] <= -5
            and current.confidence >= old.confidence - 0.01
            and any((category["delta"] or 0) < 0 for category in change["category_changes"])):
        return {"before": change["before"], "after": change["after"], "delta": change["delta"],
                "from": change["from"], "to": change["to"],
                "category_changes": change["category_changes"], "metric_changes": change["metric_changes"]}
    return None


def build_portfolio(session: Session, org: str, days: int = 90) -> dict | None:
    repos = session.scalars(select(m.Repository).where(*public_scope(session), m.Repository.org_slug == org)
                            .order_by(m.Repository.current_total.desc().nullslast(), m.Repository.slug)).all()
    if not repos:
        return None
    ids = [repo.id for repo in repos]
    eligible_ids = set(session.scalars(select(m.Repository.id).where(m.Repository.id.in_(ids), eligible_score())))
    scored = [repo for repo in repos if repo.id in eligible_ids]
    score_ids = [repo.current_score_id for repo in scored if repo.current_score_id]
    current_scores = {score.id: score for score in session.scalars(select(m.Score).where(m.Score.id.in_(score_ids)))}
    versions = {repo.id: current_scores[repo.current_score_id].methodology_version
                for repo in scored if repo.current_score_id in current_scores}
    category_values: dict[str, list[float]] = defaultdict(list)
    items = []
    alerts = []
    for repo in repos:
        for key, category in ((repo.current_categories or {}) if repo.id in eligible_ids else {}).items():
            if category.get("status") == "ok" and category.get("score") is not None:
                category_values[key].append(float(category["score"]))
        alert = _decline(session, repo, current_scores.get(repo.current_score_id)) if repo.current_score_id else None
        item = {"org": org, "slug": repo.slug, "full_name": f"{org}/{repo.slug}",
                "total": repo.current_total if repo.id in eligible_ids else None, "confidence": repo.current_confidence,
                "last_analyzed_at": repo.last_analyzed_at, "decline": alert}
        items.append(item)
        if alert:
            alerts.append(item)

    # Each repository keeps its last daily score. The point includes its denominator
    # so a changing portfolio composition is never presented as a proven score change.
    cutoff = datetime.now(UTC) - timedelta(days=days)
    rows = session.scalars(select(m.ScoreHistory).where(m.ScoreHistory.repo_id.in_(ids),
        m.ScoreHistory.day >= cutoff).order_by(m.ScoreHistory.day, m.ScoreHistory.repo_id)).all()
    latest: dict[str, float] = {}
    series = []
    grouped: dict[str, list[m.ScoreHistory]] = defaultdict(list)
    for row in rows:
        if row.methodology_version == versions.get(row.repo_id):
            grouped[row.day.date().isoformat()].append(row)
    for day, points in sorted(grouped.items()):
        for point in points:
            if point.total is None:
                latest.pop(point.repo_id, None)
            else:
                latest[point.repo_id] = point.total
        series.append({"day": day, "total": round(sum(latest.values()) / len(latest), 1) if latest else None,
                       "scored": len(latest)})
    return {"org": org, "repositories": len(repos), "scored": len(scored),
            "average_score": round(sum(repo.current_total for repo in scored) / len(scored), 1) if scored else None,
            "score_coverage_pct": round(100 * len(scored) / len(repos), 1),
            "methodology_versions": sorted(set(versions.values())),
            "categories": {key: {"average": round(sum(values) / len(values), 1), "scored": len(values)}
                           for key, values in category_values.items()},
            "history": series, "alerts": alerts, "repos": items}
