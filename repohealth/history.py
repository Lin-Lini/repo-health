"""История Repo Health Score: ежедневный срез и динамика позиции в рейтинге."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.logging import get_logger
from repohealth.public_visibility import public_scope
from repohealth.ranking import eligible_score, score_order, score_rank

log = get_logger(__name__)


def _today(now: datetime | None = None) -> datetime:
    n = now or datetime.now(UTC)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def record_point(session: Session, repo: m.Repository, score: m.Score, now: datetime | None = None) -> m.ScoreHistory:
    """Записывает или обновляет точку истории за сегодня. Вызывается сразу после расчёта Score,
    чтобы повторный анализ с улучшениями был виден в динамике без ожидания ночного среза."""
    day = _today(now)
    row = session.scalar(select(m.ScoreHistory).where(m.ScoreHistory.repo_id == repo.id, m.ScoreHistory.day == day))
    categories = {k: v.get("score") for k, v in (score.categories or {}).items()}
    if row is None:
        row = m.ScoreHistory(repo_id=repo.id, day=day, total=score.total, categories=categories,
                             methodology_version=score.methodology_version)
        session.add(row)
    else:
        if row.total != score.total or row.methodology_version != score.methodology_version:
            row.rank = None
        row.total, row.categories, row.methodology_version = score.total, categories, score.methodology_version
    if score.total is None:
        row.rank = None
    return row


def refresh_ranks(now: datetime | None = None) -> int:
    """Проставляет место в рейтинге в сегодняшних точках истории. Порядок тот же, что в leaderboard:
    Одинаковый Score означает одинаковое место; версии методики не смешиваются."""
    day = _today(now)
    with session_scope() as session:
        ranked = session.execute(
            select(m.Repository, score_rank().label("place"))
            .where(*public_scope(session), eligible_score(now)).order_by(*score_order())
        ).all()
        rows = {r.repo_id: r for r in session.scalars(select(m.ScoreHistory).where(m.ScoreHistory.day == day))}
        for row in rows.values():
            row.rank = None
        # Expired snapshots must not be carried forward as today's score in
        # portfolio history. The immutable original Score remains available.
        from repohealth.methodology.engine import load_methodology
        unranked = session.execute(select(m.Repository, m.Score).join(
            m.Score, m.Score.id == m.Repository.current_score_id).where(
                *public_scope(session), ~eligible_score(now),
                m.Score.methodology_version == str(load_methodology()["version"]))).all()
        for repo, score in unranked:
            row = record_point(session, repo, score, now=now)
            row.total, row.rank, row.categories = None, None, {}
        updated = 0
        for repo, rank in ranked:
            row = rows.get(repo.id)
            if row is None:
                score = session.get(m.Score, repo.current_score_id) if repo.current_score_id else None
                if score is None:
                    continue
                row = record_point(session, repo, score, now=now)
            score = session.get(m.Score, repo.current_score_id)
            if row.methodology_version != score.methodology_version or row.total != score.total:
                row = record_point(session, repo, score, now=now)
            row.rank = rank
            updated += 1
    log.info("history.ranks", day=day.date().isoformat(), repositories=updated)
    return updated


def series(session: Session, repo_id: str, days: int = 90, now: datetime | None = None) -> list[dict[str, Any]]:
    since = _today(now) - timedelta(days=days)
    rows = session.scalars(
        select(m.ScoreHistory).where(m.ScoreHistory.repo_id == repo_id, m.ScoreHistory.day >= since).order_by(m.ScoreHistory.day.asc())
    ).all()
    return [{"day": r.day.date().isoformat(), "total": r.total, "rank": r.rank,
             "categories": r.categories, "methodology_version": r.methodology_version} for r in rows]


def movement(points: list[dict[str, Any]], days: int) -> dict[str, Any]:
    """Изменение Score и позиции за период: сравниваем последнюю точку с ближайшей к началу периода."""
    if points and points[-1].get("methodology_version"):
        version = points[-1]["methodology_version"]
        points = [p for p in points if p.get("methodology_version") == version]
    if len(points) < 2:
        return {"days": days, "score_delta": None, "rank_delta": None}
    last, first = points[-1], points[0]
    for p in points:
        if p["day"] >= (datetime.fromisoformat(last["day"]) - timedelta(days=days)).date().isoformat():
            first = p
            break
    score_delta = None if last["total"] is None or first["total"] is None else round(last["total"] - first["total"], 1)
    rank_delta = None if last["rank"] is None or first["rank"] is None else first["rank"] - last["rank"]  # плюс = поднялся
    return {"days": days, "score_delta": score_delta, "rank_delta": rank_delta, "from": first["day"], "to": last["day"]}
