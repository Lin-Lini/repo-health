"""Единая view-model отчёта о репозитории: используется API, Markdown/PDF-отчётами и вебом.

Строится только из строк БД (Repository, Score, Snapshot, Recommendation, AnalysisRun) — без обращений к SourceCraft.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from repohealth.change_explain import explain_change
from repohealth.db import models as m
from repohealth.format import fmt_value
from repohealth.metric_evidence import missing_metric_facts, missing_recommendation_facts

CATEGORY_ORDER = ["security", "code_health", "activity", "docs", "ci", "issues"]


def verdict(total: float | None, flags: list[str], confidence: float | None = None) -> str:
    if "empty_repository" in flags:
        return "Репозиторий пуст: оценивать нечего"
    if total is None:
        return "Недостаточно данных для оценки"
    if total >= 85:
        label = "Отличное состояние"
    elif total >= 70:
        label = "Хорошее состояние, есть что улучшить"
    elif total >= 50:
        label = "Среднее состояние: заметные проблемы"
    elif total >= 30:
        label = "Слабое состояние: нужны системные улучшения"
    else:
        label = "Критическое состояние"
    if confidence is not None and confidence < 0.6:
        if total >= 70:
            return "Высокий Score, но данных недостаточно для оценки общего состояния"
        return f"Предварительная оценка: {label.lower()} (данных недостаточно для уверенного вывода)"
    return label


FLAG_TITLES = {
    "insufficient_evidence": "Недостаточно доказательств для общего Score и места в рейтинге",
    "high_risk": "Открытая High-находка: действует общий потолок 69",
    "critical_risk": "Подтверждён критический риск: действует общий потолок",
    "empty_repository": "Пустой репозиторий",
    "low_confidence": "Малый охват данных: доступно меньше трёх категорий",
    "artificial_activity": "Признаки искусственной активности",
    "ci_access_restricted": "Запуски CI недоступны: оценка по конфигурации и проверкам pull request",
}

SEVERITY_TITLES = {"critical": "Критический", "high": "Высокий", "medium": "Средний", "low": "Низкий"}
EFFORT_TITLES = {"low": "низкая", "medium": "средняя", "high": "высокая"}


def _round_score(value: float) -> float:
    return round(value * 10) / 10


def history_impact(history: list[dict[str, Any]], min_delta: float = 5.0) -> dict[str, Any] | None:
    """Выделяет заметное изменение Score и категорий между первой и последней точкой истории."""
    if history and history[-1].get("total") is None:
        return None
    points = [p for p in history if p.get("total") is not None]
    if points and points[-1].get("methodology_version"):
        version = points[-1]["methodology_version"]
        points = [p for p in points if p.get("methodology_version") == version]
    if len(points) < 2:
        return None
    first, last = points[0], points[-1]
    delta = _round_score(float(last["total"]) - float(first["total"]))
    if abs(delta) < min_delta:
        return None
    category_deltas = []
    for cid in CATEGORY_ORDER:
        before = (first.get("categories") or {}).get(cid)
        after = (last.get("categories") or {}).get(cid)
        if before is None or after is None:
            continue
        cat_delta = _round_score(float(after) - float(before))
        if abs(cat_delta) >= min_delta:
            category_deltas.append({"id": cid, "before": before, "after": after, "delta": cat_delta})
    category_deltas.sort(key=lambda item: abs(item["delta"]), reverse=True)
    return {"from": first["day"], "to": last["day"], "before": first["total"], "after": last["total"],
            "delta": delta, "category_deltas": category_deltas[:3]}


def _assemble(repo: dict[str, Any], score: dict[str, Any] | None, snapshot: dict[str, Any] | None,
              recommendations: list[dict[str, Any]], last_run: dict[str, Any] | None,
              history: list[dict[str, Any]]) -> dict[str, Any]:
    """Собирает view-model из уже подготовленных частей: источник (БД или расчёт в памяти) не важен."""
    explanation = (score or {}).get("explanation") or {}
    exp_categories = explanation.get("categories", {})
    categories = []
    for cid in CATEGORY_ORDER:
        cat = exp_categories.get(cid)
        if cat is None:
            continue
        metrics = [{
            "id": met["id"], "title": met["title"], "unit": met.get("unit", ""), "weight": met["weight"],
            "display": met.get("display", "plain"),
            "raw": met["raw"], "raw_text": fmt_value(met["raw"], met.get("unit", ""), met.get("display", "plain")),
            "norm": met["norm"], "norm_pct": None if met["norm"] is None else round(met["norm"] * 100),
            "contribution": met.get("contribution"), "evidence": met.get("evidence", []),
            "has_data": met["norm"] is not None,
            "state": met.get("state", "observed" if met["norm"] is not None else "unknown"),
            "reason": met.get("reason", ""),
        } for met in cat.get("metrics", [])]
        categories.append({
            "id": cid, "title": cat["title"], "weight": cat["weight"], "status": cat["status"],
            "score": cat["score"], "raw_score": cat.get("raw_score"), "coverage": cat.get("coverage"),
            "lower": cat.get("lower"), "upper": cat.get("upper"),
            "reason": cat.get("reason", ""), "gates": cat.get("gates", []), "modifiers": cat.get("modifiers", []),
            "metrics": metrics,
        })
    # A missing file has no blob page yet. Older captures can contain that URL;
    # keep the saved observation and point the user to the repository instead.
    missing_file_keys: set[str] = set()
    if snapshot:
        facts = snapshot.get("facts") or []
        for fact in facts:
            if (fact.get("key") == "files.readme" and (fact.get("value") or {}).get("present") is False
                    or fact.get("key") == "files.ci_config" and fact.get("value") is False):
                missing_file_keys.add(fact["key"])
        if missing_file_keys:
            snapshot = {**snapshot, "facts": [
                {**fact, "url": repo["web_url"]} if fact.get("key") in missing_file_keys else fact
                for fact in facts
            ]}
    missing_file_rules = {"ci.no_config", "docs.no_license", "docs.readme_missing", "docs.practices", "docs.policies"}
    if recommendations:
        recommendations = [
            {**r, "evidence": [
                {**e, "url": repo["web_url"]} if e.get("key") in missing_file_keys else e
                for e in (r.get("evidence") or [])
                if not (r.get("rule_id") in missing_file_rules and e.get("key") == "страница в SourceCraft")
            ]} for r in recommendations
        ]
    # Older saved recommendations for the description predate its fact key.
    # The saved meta section still contains the exact value used for scoring.
    if snapshot and "description" in ((snapshot.get("sections") or {}).get("meta") or {}):
        recommendations = [
            {**r, "evidence": [{"key": "meta.description", "url": repo["web_url"]}]}
            if r.get("rule_id") == "docs.description" and not r.get("evidence") else r
            for r in recommendations
        ]
    derived_facts, derived_links = missing_metric_facts(repo, score, snapshot)
    recommendation_facts = missing_recommendation_facts(repo, snapshot, recommendations)
    if (derived_facts or recommendation_facts) and snapshot is not None:
        snapshot = {**snapshot, "facts": [*(snapshot.get("facts") or []), *derived_facts, *recommendation_facts]}
        for category in categories:
            for metric in category["metrics"]:
                if metric["id"] in derived_links:
                    metric["evidence"] = [*metric["evidence"], derived_links[metric["id"]]]
    return {
        "repository": repo,
        "score": None if score is None else {
            "id": score.get("id"), "total": score["total"], "confidence": score["confidence"],
            "coverage_pct": score["coverage_pct"], "methodology_version": score["methodology_version"],
            "computed_at": score.get("computed_at"),
            "verdict": verdict(score["total"], score.get("flags") or [], score.get("confidence")),
            "flags": [{"id": f, "title": FLAG_TITLES.get(f, f)} for f in (score.get("flags") or [])],
            "formula": explanation.get("formula", ""),
            "assessment": explanation.get("assessment") or None,
            "strengths": score.get("strengths") or [], "weaknesses": score.get("weaknesses") or [],
            "no_data": explanation.get("no_data", []),
        },
        "categories": categories,
        "recommendations": [{
            **r,
            "severity_title": SEVERITY_TITLES.get(r.get("severity", ""), r.get("severity", "")),
            "effort_title": EFFORT_TITLES.get(r.get("effort", ""), r.get("effort", "")),
        } for r in recommendations],
        "snapshot": snapshot,
        "last_run": last_run,
        "history": history,
        "impact": history_impact(history),
        "change": None,
    }


def personal_history(session: Session, repo_id: str, user_id: str, days: int = 730) -> list[dict[str, Any]]:
    """Only the requester's completed private analyses; never use public rank history."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = session.execute(
        select(m.AnalysisRun, m.Score)
        .join(m.Score, m.Score.id == m.AnalysisRun.score_id)
        .where(m.AnalysisRun.repo_id == repo_id, m.AnalysisRun.requested_by == user_id,
               m.AnalysisRun.finished_at >= since)
        .order_by(m.AnalysisRun.finished_at.asc())
    ).all()
    by_day: dict[str, dict[str, Any]] = {}
    for run, score in rows:
        day = run.finished_at.date().isoformat()
        by_day[day] = {"day": day, "total": score.total, "rank": None,
                       "methodology_version": score.methodology_version,
                       "categories": {k: v.get("score") for k, v in (score.categories or {}).items()}}
    return list(by_day.values())


def build_repo_view(session: Session, org: str, slug: str, user_id: str | None = None) -> dict[str, Any] | None:
    """View-model из базы: текущий Score, снапшот, рекомендации, последний запуск, история."""
    repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug))
    if repo is None:
        return None
    if repo.visibility != "public" and user_id is None:
        return None
    scored_run = session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.repo_id == repo.id,
        m.AnalysisRun.requested_by == user_id, m.AnalysisRun.score_id.is_not(None))
        .order_by(m.AnalysisRun.finished_at.desc()).limit(1)) if user_id else None
    use_personal = repo.visibility != "public" or scored_run is not None
    if use_personal:
        run = session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.repo_id == repo.id,
            m.AnalysisRun.requested_by == user_id).order_by(m.AnalysisRun.created_at.desc()).limit(1))
        score_row = session.get(m.Score, scored_run.score_id) if scored_run else None
        snap_row = session.get(m.Snapshot, score_row.snapshot_id) if score_row else None
        hist = personal_history(session, repo.id, user_id)
    else:
        score_row = session.get(m.Score, repo.current_score_id) if repo.current_score_id else None
        snap_row = session.get(m.Snapshot, score_row.snapshot_id) if score_row else session.scalar(
            select(m.Snapshot).where(m.Snapshot.repo_id == repo.id).order_by(m.Snapshot.collected_at.desc()).limit(1))
        run = session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.repo_id == repo.id,
            m.AnalysisRun.requested_by.is_(None)).order_by(m.AnalysisRun.created_at.desc()).limit(1))
        hist = session.scalars(select(m.ScoreHistory).where(m.ScoreHistory.repo_id == repo.id).order_by(m.ScoreHistory.day.asc())).all()
        if score_row:
            source_run = session.get(m.AnalysisRun, snap_row.run_id) if snap_row and snap_row.run_id else session.scalar(
                select(m.AnalysisRun).where(m.AnalysisRun.score_id == score_row.id,
                                            m.AnalysisRun.repo_id == repo.id,
                                            m.AnalysisRun.requested_by.is_(None)).limit(1))
            if source_run is None or source_run.requested_by is not None or source_run.repo_id != repo.id:
                score_row = None
                snap_row = session.scalar(
                    select(m.Snapshot).join(m.AnalysisRun, m.AnalysisRun.id == m.Snapshot.run_id)
                    .where(m.Snapshot.repo_id == repo.id, m.AnalysisRun.requested_by.is_(None))
                    .order_by(m.Snapshot.collected_at.desc()).limit(1))
    rec_rows = session.scalars(
        select(m.Recommendation).where(m.Recommendation.score_id == score_row.id).order_by(m.Recommendation.priority.desc())
    ).all() if score_row else []
    change = None
    if score_row and snap_row:
        prior = session.execute(
            select(m.Score, m.Snapshot)
            .join(m.Snapshot, m.Snapshot.id == m.Score.snapshot_id)
            .join(m.AnalysisRun, m.AnalysisRun.score_id == m.Score.id)
            .where(m.Score.repo_id == repo.id,
                   m.Score.methodology_version == score_row.methodology_version,
                   m.Snapshot.collected_at < snap_row.collected_at,
                   m.AnalysisRun.requested_by == (user_id if use_personal else None))
            .order_by(m.Snapshot.collected_at.desc()).limit(1)
        ).first()
        if prior:
            previous_score, previous_snapshot = prior
            previous_recommendations = session.scalars(
                select(m.Recommendation).where(m.Recommendation.score_id == previous_score.id)
            ).all()
            change = explain_change(previous_score, previous_snapshot, previous_recommendations,
                                    score_row, snap_row, rec_rows)

    score = None if score_row is None else {
        "id": score_row.id, "total": score_row.total, "confidence": score_row.confidence,
        "coverage_pct": score_row.coverage_pct, "methodology_version": score_row.methodology_version,
        "computed_at": score_row.computed_at, "flags": score_row.flags, "strengths": score_row.strengths,
        "weaknesses": score_row.weaknesses, "explanation": score_row.explanation,
    }
    snapshot = None if snap_row is None else {
        "id": snap_row.id, "collected_at": snap_row.collected_at, "content_hash": snap_row.content_hash,
        "size_class": snap_row.size_class, "coverage": snap_row.coverage,
        "facts": snap_row.data.get("facts", []),
        "sections": {k: v for k, v in snap_row.data.items() if k not in ("facts", "coverage")},
    }
    recommendations = [{
        "id": r.id, "rule_id": r.rule_id, "category": r.category, "priority": r.priority, "severity": r.severity,
        "effort": r.effort, "title": r.title, "problem": r.problem, "why": r.why, "action": r.action,
        "evidence": r.evidence or [], "expected_delta": r.expected_delta, "delta_note": r.delta_note or "",
    } for r in rec_rows]
    last_run = None if run is None else {
        "id": run.id, "status": run.status, "trigger": run.trigger, "kind": run.kind, "started_at": run.started_at,
        "finished_at": run.finished_at, "source_statuses": run.source_statuses, "unchanged": run.unchanged, "error": run.error,
    }
    repo_dict = {
        "id": repo.id, "org": repo.org_slug, "slug": repo.slug, "full_name": f"{repo.org_slug}/{repo.slug}",
        "web_url": repo.web_url, "description": repo.description or "", "language": repo.language,
        "visibility": repo.visibility, "default_branch": repo.default_branch, "is_empty": repo.is_empty,
        "likes": repo.likes_total, "reactions": repo.reactions or {}, "rating_percentile": repo.rating_percentile,
        "last_updated": repo.last_updated, "last_analyzed_at": run.finished_at if use_personal and run else repo.last_analyzed_at,
        "analysis_kind": run.kind if use_personal and run else repo.analysis_kind, "has_signals": repo.has_signals, "tier": repo.tier,
        "analysis_scope": "personal" if use_personal else "public",
    }
    history = hist if use_personal else [{"day": h.day, "total": h.total, "rank": h.rank,
                                          "categories": h.categories, "methodology_version": h.methodology_version} for h in hist]
    view = _assemble(repo_dict, score, snapshot, recommendations, last_run, history)
    view["change"] = change
    # Daily history may contain methodology-only rescoring of the same snapshot.
    # Show a delta in the report only when two real analyses are comparable.
    view["impact"] = None if not change or not change["comparable"] or change["delta"] is None else {
        "from": change["from"], "to": change["to"], "before": change["before"], "after": change["after"],
        "delta": change["delta"],
        "category_deltas": [item for item in change["category_changes"] if item["delta"] is not None][:3],
    }
    return view


def view_from_score(snapshot: Any, result: Any) -> dict[str, Any]:
    """View-model прямо из снапшота и результата расчёта, без базы: для CLI, тестов и предпросмотра."""
    meta = snapshot.meta
    repo = {
        "id": meta.id, "org": meta.org, "slug": meta.slug, "full_name": f"{meta.org}/{meta.slug}",
        "web_url": meta.web_url, "description": meta.description or "", "language": meta.language,
        "visibility": meta.visibility, "default_branch": meta.default_branch, "is_empty": meta.is_empty,
        "likes": sum(meta.reactions.values()), "reactions": meta.reactions, "rating_percentile": meta.rating_percentile,
        "last_updated": meta.last_updated, "last_analyzed_at": snapshot.collected_at,
        "analysis_kind": "empty" if meta.is_empty else "full", "has_signals": True, "tier": "manual",
    }
    row = result.as_row()
    score = {"id": None, "computed_at": result.computed_at, **row}
    payload = snapshot.model_dump(mode="json")
    snap = {"id": None, "collected_at": snapshot.collected_at, "content_hash": snapshot.content_hash(),
            "size_class": snapshot.size_class, "coverage": payload.get("coverage", {}),
            "facts": payload.get("facts", []),
            "sections": {k: v for k, v in payload.items() if k not in ("facts", "coverage")}}
    return _assemble(repo, score, snap, result.recommendations, None, [])


def isoformat(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value or "")
