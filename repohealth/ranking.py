"""Shared eligibility and ordering for public scores, pages and daily history."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select

from repohealth.db import models as m
from repohealth.methodology.engine import load_methodology


def eligible_score(now: datetime | None = None):
    """Never mix methodology versions or rank an orphaned/stale score cache."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=load_methodology()["max_ranking_snapshot_age_days"])
    return exists(select(m.Score.id).join(m.Snapshot, m.Snapshot.id == m.Score.snapshot_id).where(
        m.Snapshot.repo_id == m.Repository.id,
        m.Snapshot.collected_at >= cutoff,
        m.Snapshot.collected_at <= now,
        m.Score.id == m.Repository.current_score_id,
        m.Score.repo_id == m.Repository.id,
        m.Score.methodology_version == str(load_methodology()["version"]),
        m.Score.total.is_not(None),
        m.Score.total == m.Repository.current_total,
    ).correlate(m.Repository))


def score_order():
    # Coverage only stabilises presentation within equal scores. Popularity and
    # repository update timestamps cannot improve a health ranking.
    return (m.Repository.current_total.desc().nullslast(),
            m.Repository.current_confidence.desc().nullslast(),
            m.Repository.org_slug.asc(), m.Repository.slug.asc(), m.Repository.id.asc())


def score_rank():
    # Competition ranking: equal displayed scores share a place (1, 1, 3).
    return func.rank().over(order_by=m.Repository.current_total.desc())
