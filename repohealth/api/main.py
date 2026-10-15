"""Публичный и приватный REST API сервиса Repo Health (ТЗ, раздел 12)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from repohealth import __version__, history
from repohealth.api.auth import _current_sourcecraft_access, current_user, visibility_guard
from repohealth.api.auth import router as auth_router
from repohealth.api.badge import category_badge, score_badge
from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.db.session import get_sessionmaker
from repohealth.logging import configure_logging
from repohealth.public_visibility import public_scope, verify_public_repo
from repohealth.ranking import eligible_score, score_order, score_rank
from repohealth.views import CATEGORY_ORDER, build_repo_view, personal_history

configure_logging()
app = FastAPI(
    title="SourceCraft Repo Health API",
    version=__version__,
    description="Оценка состояния репозиториев SourceCraft: Repo Health Score 0–100, факты, рекомендации и рейтинг.",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
_settings = get_settings()
allowed_origins = [_settings.public_base_url]
if _settings.public_base_url.startswith("http://localhost") or _settings.public_base_url.startswith("http://127.0.0.1"):
    allowed_origins.extend(["http://localhost:3000", "http://localhost:3001", "http://127.0.0.1:3000", "http://127.0.0.1:3001"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)
app.add_middleware(SessionMiddleware, secret_key=_settings.session_secret, session_cookie="repohealth_session",
                   https_only=_settings.api_base_url.startswith("https://"), same_site="lax", max_age=14 * 24 * 3600)
app.include_router(auth_router)


def db() -> Session:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


DB = Annotated[Session, Depends(db)]


class RepoSummary(BaseModel):
    rank: int | None = None
    id: str
    org: str
    slug: str
    full_name: str
    web_url: str
    language: str | None
    description: str
    total: float | None
    confidence: float | None
    categories: dict | None
    likes: int
    reactions: dict
    rating_percentile: int | None
    last_updated: datetime | None
    last_analyzed_at: datetime | None
    analysis_kind: str | None
    has_signals: bool
    rank_delta_30d: int | None = None
    score_delta_30d: float | None = None


def _summary(r: m.Repository, rank: int | None = None) -> RepoSummary:
    return RepoSummary(
        rank=rank, id=r.id, org=r.org_slug, slug=r.slug, full_name=f"{r.org_slug}/{r.slug}", web_url=r.web_url,
        language=r.language, description=r.description or "", total=r.current_total, confidence=r.current_confidence,
        categories=r.current_categories, likes=r.likes_total, reactions=r.reactions or {},
        rating_percentile=r.rating_percentile, last_updated=r.last_updated, last_analyzed_at=r.last_analyzed_at,
        analysis_kind=r.analysis_kind, has_signals=r.has_signals,
    )


def _global_score_order():
    """One stable order for current places, history, and filtered views."""
    return score_order()


def _repo_or_404(session: Session, org: str, slug: str, request: Request | None = None) -> m.Repository:
    repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug))
    if repo is None:
        raise HTTPException(404, "репозиторий не найден в индексе сервиса")
    if request is not None:
        visibility_guard(request, session, repo)
    return repo


def _view_or_404(session: Session, org: str, slug: str, request: Request | None = None) -> dict[str, Any]:
    repo = _repo_or_404(session, org, slug, request)
    user = current_user(request, session) if request is not None else None
    if user is not None and repo.visibility == "public":
        has_personal = session.scalar(select(m.PrivateAnalysis).where(
            m.PrivateAnalysis.repo_id == repo.id, m.PrivateAnalysis.user_id == user.id))
        if has_personal:
            try:
                if not _current_sourcecraft_access(session, user, repo):
                    user = None
            except HTTPException:
                user = None
    view = build_repo_view(session, org, slug, user_id=user.id if user else None)
    if view is None:
        raise HTTPException(404, "репозиторий не найден в индексе сервиса")
    return view


# ----------------------------------------------------------------- служебное
@app.get("/health", tags=["Служебное"])
@app.get("/healthz", tags=["Служебное"])
def health(session: DB) -> dict:
    session.execute(select(1))
    return {"status": "ok", "version": __version__, "time": datetime.now(UTC).isoformat()}


@app.get("/api/v1/stats", tags=["Служебное"])
def stats(session: DB) -> dict:
    from repohealth.runtime_settings import sourcecraft_pat_configured
    from repohealth.screening import screening_summary

    settings = get_settings()
    public = public_scope(session)
    total = session.scalar(select(func.count()).select_from(m.Repository).where(*public))
    scored = session.scalar(select(func.count()).select_from(m.Repository).where(*public, eligible_score()))
    by_tier = dict(session.execute(select(m.Repository.tier, func.count()).where(*public).group_by(m.Repository.tier)).all())
    runs_24h = dict(session.execute(
        select(m.AnalysisRun.status, func.count()).join(m.Repository, m.Repository.id == m.AnalysisRun.repo_id)
        .where(*public, m.AnalysisRun.requested_by.is_(None),
               m.AnalysisRun.created_at > datetime.now(UTC) - timedelta(hours=24)).group_by(m.AnalysisRun.status)
    ).all())
    avg = session.scalar(select(func.avg(m.Repository.current_total)).where(*public, eligible_score()))
    last_complete = session.scalar(select(m.DiscoveryRun.finished_at).where(m.DiscoveryRun.status == "completed")
        .order_by(m.DiscoveryRun.finished_at.desc()).limit(1))
    latest_discovery = session.scalar(select(m.DiscoveryRun).order_by(m.DiscoveryRun.started_at.desc()).limit(1))
    catalog_checkpoint = session.get(m.CatalogCheckpoint, "public")
    discovery_status = latest_discovery.status if latest_discovery else None
    if latest_discovery and discovery_status == "running" and latest_discovery.updated_at:
        heartbeat = latest_discovery.updated_at
        if heartbeat.tzinfo is None:
            heartbeat = heartbeat.replace(tzinfo=UTC)
        if heartbeat < datetime.now(UTC) - timedelta(hours=max(settings.discovery_hours * 2, 2)):
            discovery_status = "stalled"
    last_analysis_at = session.scalar(select(func.max(m.AnalysisRun.finished_at))
        .join(m.Repository, m.Repository.id == m.AnalysisRun.repo_id)
        .where(*public, m.AnalysisRun.requested_by.is_(None), m.AnalysisRun.status.in_(["done", "partial"])))
    coverage = (scored / total * 100) if total else 0
    return {"repositories": total, "scored": scored, "average_score": round(avg, 1) if avg is not None else None,
            "score_coverage_pct": round(coverage, 1), "unscored": max((total or 0) - (scored or 0), 0),
            "can_request_repository": sourcecraft_pat_configured(session=session, settings=settings),
            "by_tier": by_tier, "runs_24h": runs_24h, "screening": screening_summary(session),
            "sync": {"source": "SourceCraft", "catalog_synced_at": last_complete, "last_analysis_at": last_analysis_at,
                     "discovery_hours": settings.discovery_hours, "screening_minutes": settings.screening_minutes,
                     "catalog_cycle_processed": catalog_checkpoint.processed if catalog_checkpoint else 0,
                     "catalog_resume_pending": bool(catalog_checkpoint and catalog_checkpoint.page_token),
                     "latest_discovery": {"status": discovery_status, "started_at": latest_discovery.started_at,
                         "updated_at": latest_discovery.updated_at, "seen": latest_discovery.seen,
                         "new": latest_discovery.new, "changed": latest_discovery.changed,
                         "org_added": latest_discovery.org_added, "deactivated": latest_discovery.deactivated,
                         "failed_orgs": latest_discovery.failed_orgs, "stop_reason": latest_discovery.stop_reason}
                     if latest_discovery else None}}


@app.get("/api/v1/screening", tags=["Служебное"])
def screening_status(session: DB) -> dict:
    """Покрытие каталога и оставшаяся поверхность для первичного анализа."""
    from repohealth.screening import screening_summary

    return screening_summary(session)


@app.post("/api/v1/webhooks/sourcecraft", tags=["Служебное"])
async def sourcecraft_webhook(request: Request, session: DB) -> dict:
    """Signed default-branch push dispatches just its public repository."""
    from repohealth.queueing import claim, mark_dispatched
    from repohealth.screening import is_heavy
    from repohealth.webhooks import already_analyzed_push, verify_push
    from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

    length = request.headers.get("content-length", "0") or "0"
    if not length.isdecimal() or int(length) > 1_000_000:
        raise HTTPException(413, "событие слишком велико")
    push = verify_push(await request.body(), request.headers.get("x-src-webhook-id"),
                       request.headers.get("x-src-signature"), request.headers.get("x-src-event"),
                       request.headers.get("x-src-event-id"))
    if push is None:
        return {"status": "ignored"}
    repo = session.scalar(select(m.Repository).where(*public_scope(session), m.Repository.id == push["repo_id"]))
    if repo is None:
        return {"status": "ignored"}
    verify_public_repo(session, repo)
    if already_analyzed_push(session, repo, push["after_sha"]):
        return {"status": "already_analyzed"}
    pending = session.get(m.WebhookPush, repo.id)
    if pending is None:
        session.add(m.WebhookPush(repo_id=repo.id, after_sha=push["after_sha"]))
    else:
        pending.after_sha = push["after_sha"]
    session.commit()
    heavy = is_heavy(repo)
    if not claim(session, repo.id, "heavy" if heavy else "default", trigger="webhook"):
        return {"status": "already_queued"}
    session.commit()
    try:
        (analyze_repo_heavy if heavy else analyze_repo).send(repo.org_slug, repo.slug, "webhook")
        mark_dispatched(session, repo.id)
        session.commit()
    except Exception:
        session.rollback()
        return {"status": "queued", "delivery": "retrying"}
    return {"status": "queued", "repository": f"{repo.org_slug}/{repo.slug}"}


class CatalogRequestBody(BaseModel):
    repository: str = Field(min_length=3, max_length=700)


@app.post("/api/v1/catalog/request", tags=["Рейтинг"])
def request_catalog_repository(body: CatalogRequestBody, session: DB, request: Request) -> dict:
    """Проверить и добавить пропущенный публичный репозиторий; права пользователя не используются."""
    from repohealth.catalog_request import CatalogRequestError, request_public_repository

    try:
        return request_public_repository(session, body.repository, request.client.host if request.client else "unknown")
    except CatalogRequestError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@app.get("/api/v1/readiness", tags=["Служебное"])
def readiness(production: bool = Query(False, description="Строгие проверки для публичного сервера")) -> JSONResponse:
    """Проверка готовности окружения: секреты, БД, Redis, методика, PDF и URLs. Секреты не раскрываются."""
    from repohealth.doctor import run_doctor

    result = run_doctor(production=production, network=False)
    return JSONResponse(result, status_code=503 if result["status"] == "fail" else 200)


@app.get("/api/v1/methodology", tags=["Методика"])
def methodology() -> dict:
    """Методика расчёта целиком: веса, метрики, нормализаторы и ограничения."""
    from repohealth.methodology.engine import load_methodology
    from repohealth.recommend.engine import load_rules

    meth = load_methodology()
    rules = load_rules()
    return {"methodology": meth, "rules": [{k: v for k, v in r.items() if k != "when"} for r in rules["rules"]],
            "severity_weight": rules["severity_weight"], "effort_weight": rules["effort_weight"]}


@app.get("/api/v1/methodology.md", response_class=PlainTextResponse, tags=["Методика"])
def methodology_markdown() -> str:
    from repohealth.methodology.docgen import render_markdown

    return render_markdown()


# ----------------------------------------------------------------- рейтинг
def _leaderboard_statement(session: Session, language: str | None, include_unscored: bool, min_confidence: float,
                           with_ci: bool | None, security_status: str | None, q: str | None):
    """Keep the list and its pagination count on exactly the same filters."""
    stmt = select(m.Repository).where(*public_scope(session))
    if include_unscored:
        stmt = stmt.where(or_(m.Repository.current_total.is_(None), eligible_score()))
    else:
        stmt = stmt.where(eligible_score())
    if min_confidence > 0:
        stmt = stmt.where(m.Repository.current_confidence >= min_confidence)
    if language:
        stmt = stmt.where(m.Repository.language.is_(None)) if language == "none" else stmt.where(m.Repository.language == language)
    if q and q.strip():
        # Repository names often contain underscores. Treat the search as text,
        # not as a SQL LIKE pattern where '_' and '%' broaden the result set.
        literal = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where((m.Repository.org_slug + "/" + m.Repository.slug).ilike(f"%{literal}%", escape="\\"))
    if with_ci is not None:
        stmt = stmt.join(m.Score, m.Score.id == m.Repository.current_score_id)
        configured = m.Score.explanation["raw"]["ci.config_present"].as_boolean()
        if with_ci:
            stmt = stmt.where(configured.is_(True))
        else:
            stmt = stmt.join(m.Snapshot, m.Snapshot.id == m.Score.snapshot_id).where(
                configured.is_(False), m.Snapshot.coverage["tree"]["status"].as_string() == "ok")
    if security_status:
        sec_status = m.Repository.current_categories["security"]["status"].as_string()
        sec_score = m.Repository.current_categories["security"]["score"].as_float()
        if security_status == "no_data":
            stmt = stmt.where(sec_status.is_distinct_from("ok"))
        elif security_status == "issues":
            stmt = stmt.where(sec_status == "ok", sec_score < 60)
        else:
            stmt = stmt.where(sec_status == "ok", sec_score >= 60)
    return stmt


@app.get("/api/v1/leaderboard/count", tags=["Рейтинг"])
def leaderboard_count(
    session: DB,
    language: str | None = Query(None, description="Фильтр по языку; `none` — язык не определён"),
    include_unscored: bool = Query(False),
    min_confidence: float = Query(0.0, ge=0, le=1),
    with_ci: bool | None = Query(None),
    security_status: Literal["ok", "issues", "no_data"] | None = Query(
        None, description="ok — Security 60–100; issues — ниже 60; no_data — категория не оценена"
    ),
    q: str | None = Query(None),
) -> dict[str, int]:
    stmt = _leaderboard_statement(session, language, include_unscored, min_confidence, with_ci, security_status, q)
    return {"total": session.scalar(select(func.count()).select_from(stmt.subquery())) or 0}


@app.get("/api/v1/leaderboard", response_model=list[RepoSummary], tags=["Рейтинг"])
def leaderboard(
    session: DB,
    language: str | None = Query(None, description="Фильтр по языку; `none` — язык не определён"),
    sort: Literal["score", "likes", "activity"] = "score",
    include_unscored: bool = Query(False, description="Показывать репозитории без рассчитанного Score"),
    min_confidence: float = Query(0.0, ge=0, le=1, description="Минимальная достоверность оценки"),
    with_ci: bool | None = Query(None, description="Только репозитории с настроенным CI"),
    security_status: Literal["ok", "issues", "no_data"] | None = Query(
        None, description="ok — Security 60–100; issues — ниже 60; no_data — категория не оценена"
    ),
    q: str | None = Query(None, description="Поиск по имени org/slug"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> list[RepoSummary]:
    """Рейтинг здоровья. Score определяет место; одинаковые баллы делят позицию. Лайки доступны отдельной сортировкой."""
    stmt = _leaderboard_statement(session, language, include_unscored, min_confidence, with_ci, security_status, q)
    order = {
        "score": _global_score_order(),
        "likes": (m.Repository.likes_total.desc(), m.Repository.current_total.desc().nullslast()),
        "activity": (m.Repository.last_updated.desc().nullslast(), m.Repository.current_total.desc().nullslast()),
    }[sort]
    rows = session.scalars(stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)).all()
    rank_map: dict[str, int] = {}
    if sort == "score" and rows:
        global_ranks = (select(m.Repository.id.label("repo_id"),
                               score_rank().label("place"))
                        .where(*public_scope(session), eligible_score()).subquery())
        rank_map = dict(session.execute(select(global_ranks.c.repo_id, global_ranks.c.place)
                                        .where(global_ranks.c.repo_id.in_([r.id for r in rows]))).all())
    out = [_summary(r, rank_map.get(r.id)) for r in rows]
    if rows:
        point_rows = session.scalars(
            select(m.ScoreHistory).where(m.ScoreHistory.repo_id.in_([r.id for r in rows]),
                                         m.ScoreHistory.day >= datetime.now(UTC) - timedelta(days=31))
            .order_by(m.ScoreHistory.day.asc())).all()
        versions = {score_id: version for score_id, version in session.execute(
            select(m.Score.id, m.Score.methodology_version).where(
                m.Score.id.in_([r.current_score_id for r in rows if r.current_score_id]))
        )}
        repo_versions = {r.id: versions.get(r.current_score_id) for r in rows}
        points = {}
        today = datetime.now(UTC).date()
        for point in point_rows:
            if point.day.date() < today and point.methodology_version == repo_versions.get(point.repo_id):
                points.setdefault(point.repo_id, point)
        for item in out:
            old = points.get(item.id)
            if old and old.rank and item.rank:
                item.rank_delta_30d = old.rank - item.rank
            if old and old.total is not None and item.total is not None:
                item.score_delta_30d = round(item.total - old.total, 1)
    return out


@app.get("/api/v1/languages", tags=["Рейтинг"])
def languages(session: DB) -> list[dict]:
    rows = session.execute(
        select(m.Repository.language, func.count()).where(*public_scope(session), eligible_score())
        .group_by(m.Repository.language).order_by(func.count().desc())
    ).all()
    return [{"language": lang or "none", "count": n} for lang, n in rows]


@app.get("/api/v1/portfolios/{org}", tags=["Портфель"])
def organization_portfolio(org: str, session: DB, days: int = Query(90, ge=7, le=365)) -> dict:
    """Public organization scores, history, and evidence-backed decline notices."""
    from repohealth.portfolio import build_portfolio

    result = build_portfolio(session, org, days)
    if result is None:
        raise HTTPException(404, "публичная организация не найдена в каталоге")
    return result


@app.get("/api/v1/compare", tags=["Рейтинг"])
def compare(session: DB, repos: str = Query(..., description="Список через запятую: org/slug,org/slug")) -> dict:
    """Сравнение до пяти репозиториев по категориям."""
    names = [x.strip() for x in repos.split(",") if x.strip()]
    if len(names) < 2:
        raise HTTPException(400, "нужно минимум два репозитория")
    if len(names) > 5:
        raise HTTPException(400, "можно сравнить не больше пяти репозиториев")
    if len(names) != len(set(names)):
        raise HTTPException(400, "репозитории в сравнении должны быть уникальными")
    items = []
    selected: list[m.Repository] = []
    versions: list[str | None] = []
    for name in names:
        org, _, slug = name.partition("/")
        repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug))
        if repo is None or repo.visibility != "public" or not repo.is_active:
            raise HTTPException(404, f"репозиторий {name} не найден")
        verify_public_repo(session, repo)
        selected.append(repo)
        score = session.get(m.Score, repo.current_score_id) if repo.current_score_id else None
        versions.append(score.methodology_version if score else None)
        items.append(_summary(repo))
    return {"repositories": items, "categories": CATEGORY_ORDER,
            "common_basis": _common_comparison_basis(selected, versions)}


def _common_comparison_basis(repos: list[m.Repository], versions: list[str | None]) -> dict:
    """Recalculate only shared measured categories; never substitute missing ones with zero."""
    if any(repo.current_total is None for repo in repos):
        return {"status": "unavailable", "reason": "Сначала нужен Score для каждого проекта."}
    if len(set(versions)) != 1 or versions[0] is None:
        return {"status": "unavailable", "reason": "Проекты оценены разными версиями методики."}
    if versions[0] and versions[0].split(".")[0] == "2":
        return {"status": "unavailable", "reason": "Эта методика сравнивает диапазоны и подтверждённые минимумы. Пересчёт по пересечению категорий скрывал бы неизвестные данные."}
    evaluated = [
        {cid for cid in CATEGORY_ORDER if (repo.current_categories or {}).get(cid, {}).get("status") == "ok"
         and (repo.current_categories or {}).get(cid, {}).get("score") is not None}
        for repo in repos
    ]
    shared = [cid for cid in CATEGORY_ORDER if all(cid in categories for categories in evaluated)]
    if len(shared) < 2:
        return {"status": "unavailable", "reason": "Меньше двух общих оценённых категорий."}
    weights: dict[str, float] = {}
    for cid in shared:
        values = [float(repo.current_categories[cid].get("weight") or 0) for repo in repos]
        if values[0] <= 0 or any(abs(value - values[0]) > 1e-6 for value in values[1:]):
            return {"status": "unavailable", "reason": "Веса категорий в оценках различаются."}
        weights[cid] = values[0]
    denominator = sum(weights.values())
    return {
        "status": "ok", "methodology_version": versions[0], "categories": shared,
        "weight_pct": round(denominator, 1), "different_coverage": any(categories != evaluated[0] for categories in evaluated[1:]),
        "scores": {repo.id: round(sum(weights[cid] * float(repo.current_categories[cid]["score"]) for cid in shared)
                                  / denominator, 1) for repo in repos},
    }


# ----------------------------------------------------------------- репозиторий
@app.get("/api/v1/repos/{org}/{slug}", tags=["Репозиторий"])
def repo_detail(org: str, slug: str, session: DB, request: Request) -> dict:
    """Полная карточка: Score, категории с метриками, рекомендации, факты, покрытие источников, история."""
    return _view_or_404(session, org, slug, request)


@app.get("/api/v1/repos/{org}/{slug}/recommendations", tags=["Репозиторий"])
def repo_recommendations(org: str, slug: str, session: DB, request: Request) -> list[dict]:
    return _view_or_404(session, org, slug, request)["recommendations"]


@app.get("/api/v1/repos/{org}/{slug}/facts", tags=["Репозиторий"])
def repo_facts(org: str, slug: str, session: DB, request: Request) -> dict:
    view = _view_or_404(session, org, slug, request)
    snap = view["snapshot"] or {}
    return {"collected_at": snap.get("collected_at"), "content_hash": snap.get("content_hash"),
            "coverage": snap.get("coverage", {}), "facts": snap.get("facts", [])}


@app.post("/api/v1/repos/{org}/{slug}/ai-summary", tags=["Репозиторий"])
def repo_ai_summary(org: str, slug: str, session: DB, request: Request) -> dict:
    """По запросу сформировать сводку из сохранённого публичного Score, без повторного анализа."""
    from repohealth.ai_summary import get_or_generate

    repo = _repo_or_404(session, org, slug, request)
    if repo.visibility != "public" or not repo.is_active:
        raise HTTPException(404, "сводка доступна только для открытых проектов")
    view = build_repo_view(session, org, slug)  # исключает персональные результаты из внешнего запроса
    if view is None:
        raise HTTPException(404, "публичная оценка не найдена")
    return get_or_generate(session, view, get_settings(), actor=request.client.host if request.client else "unknown")


@app.get("/api/v1/repos/{org}/{slug}/readme-check", tags=["Репозиторий"])
def repo_readme_check(org: str, slug: str, session: DB, request: Request) -> dict:
    """Сверить README на SHA сохранённого снимка с уже собранными публичными фактами."""
    from repohealth.readme_check import check_readme

    repo = _repo_or_404(session, org, slug, request)
    if repo.visibility != "public" or not repo.is_active:
        raise HTTPException(404, "проверка доступна только для открытых проектов")
    view = build_repo_view(session, org, slug)
    if view is None:
        raise HTTPException(404, "публичный снимок не найден")
    return check_readme(view, get_settings())


@app.get("/api/v1/repos/{org}/{slug}/history", tags=["Репозиторий"])
def repo_history(org: str, slug: str, session: DB, request: Request, days: int = Query(90, ge=1, le=730)) -> dict:
    view = _view_or_404(session, org, slug, request)
    repo_id = view["repository"]["id"]
    points = personal_history(session, repo_id, current_user(request, session).id, days=days) if view["repository"]["analysis_scope"] == "personal" else history.series(session, repo_id, days=days)
    return {"points": points, "movement": {"7d": history.movement(points, 7), "30d": history.movement(points, 30)}}


@app.get("/api/v1/repos/{org}/{slug}/runs", tags=["Репозиторий"])
def repo_runs(org: str, slug: str, session: DB, request: Request) -> list[dict]:
    view = _view_or_404(session, org, slug, request)
    stmt = select(m.AnalysisRun).where(m.AnalysisRun.repo_id == view["repository"]["id"])
    if view["repository"]["analysis_scope"] == "personal":
        stmt = stmt.where(m.AnalysisRun.requested_by == current_user(request, session).id)
    else:
        stmt = stmt.where(m.AnalysisRun.requested_by.is_(None))
    runs = session.scalars(stmt.order_by(m.AnalysisRun.created_at.desc()).limit(20)).all()
    return [{"id": x.id, "status": x.status, "trigger": x.trigger, "kind": x.kind, "created_at": x.created_at,
             "started_at": x.started_at, "finished_at": x.finished_at, "source_statuses": x.source_statuses,
             "unchanged": x.unchanged, "error": x.error, "api_requests": x.api_requests} for x in runs]


class WhatIfRequest(BaseModel):
    rule_ids: list[str] = Field(default_factory=list, description="Идентификаторы рекомендаций, которые считаем выполненными")
    recommendation_ids: list[str] = Field(default_factory=list, description="UUID рекомендаций из ответа страницы репозитория")
    overrides: dict[str, Any] = Field(default_factory=dict, description="Прямая подмена сырых метрик (для экспериментов)")


@app.post("/api/v1/repos/{org}/{slug}/whatif", tags=["Репозиторий"])
def whatif(org: str, slug: str, session: DB, request: Request, body: Annotated[WhatIfRequest, Body()]) -> dict:
    """Пересчёт Score по той же методике, как если бы выбранные рекомендации были выполнены."""
    from repohealth.methodology.engine import comparable_score_delta, load_methodology, score_snapshot
    from repohealth.recommend.engine import known_rule_ids, overrides_for_rules, security_clean_scan_unverified
    from repohealth.snapshot.models import Snapshot as SnapModel

    view = _view_or_404(session, org, slug, request)
    score_id = (view.get("score") or {}).get("id")
    score = session.get(m.Score, score_id) if score_id else None
    snap_row = session.get(m.Snapshot, score.snapshot_id) if score else None
    if snap_row is None:
        raise HTTPException(404, "нет снапшота для расчёта")
    if score.methodology_version != str(load_methodology()["version"]):
        raise HTTPException(409, "оценка рассчитана по прежней методике; сначала требуется пересчёт")
    rule_ids = list(dict.fromkeys(body.rule_ids))
    if body.recommendation_ids:
        if not score_id:
            raise HTTPException(404, "нет актуальных рекомендаций для расчёта")
        rows = session.scalars(
            select(m.Recommendation).where(
                m.Recommendation.score_id == score_id,
                m.Recommendation.id.in_(body.recommendation_ids),
            )
        ).all()
        by_id = {r.id: r.rule_id for r in rows}
        missing = [rid for rid in body.recommendation_ids if rid not in by_id]
        if missing:
            raise HTTPException(400, f"неизвестные рекомендации: {', '.join(missing)}")
        rule_ids = list(dict.fromkeys([*rule_ids, *[by_id[rid] for rid in body.recommendation_ids]]))
    unknown = set(rule_ids) - known_rule_ids()
    if unknown:
        raise HTTPException(400, f"неизвестные правила: {', '.join(sorted(unknown))}")
    snapshot = SnapModel.model_validate(snap_row.data)
    base = score_snapshot(snapshot, with_recommendations=False)
    if base.total != score.total or set(score.categories or {}) != set(base.categories) or any(
        base.categories[cid].status != stored.get("status") or base.categories[cid].score != stored.get("score")
        for cid, stored in (score.categories or {}).items()
    ):
        raise HTTPException(409, "сохранённая оценка не совпадает с повторным расчётом; сначала требуется пересчёт")
    overrides = {**overrides_for_rules(rule_ids, snap=snapshot, raw=base.raw), **body.overrides}
    simulated = score_snapshot(snapshot, overrides=overrides, with_recommendations=False)
    delta = comparable_score_delta(base, simulated)
    unverified_clean_scan = security_clean_scan_unverified(snapshot, overrides)
    if unverified_clean_scan:
        delta = None
    return {
        "base": {"total": base.total, "categories": {k: v.score for k, v in base.categories.items()}},
        "simulated": {"total": simulated.total, "categories": {k: v.score for k, v in simulated.categories.items()}},
        "delta": delta,
        "comparable": delta is not None,
        "reason": None if delta is not None else (
            "Чистый скан AppSec на текущем коммите ещё не подтверждён; прирост Score нельзя обещать."
            if unverified_clean_scan else "Набор категорий с данными изменился; общий Score пока нельзя сравнить."
        ),
        "applied_rules": rule_ids, "overrides": overrides,
    }


@app.post("/api/v1/repos/{org}/{slug}/analyze", tags=["Репозиторий"])
def trigger_analysis(org: str, slug: str, session: DB) -> dict:
    """Ручной запуск анализа публичного репозитория. Cooldown защищает от накрутки повторами."""
    from repohealth.queueing import claim, mark_dispatched
    from repohealth.worker.tasks import analyze_repo

    repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug,
                                              m.Repository.visibility == "public", m.Repository.is_active.is_(True)))
    if repo is None:
        raise HTTPException(404, "публичный репозиторий не найден в индексе сервиса")
    verify_public_repo(session, repo)
    cooldown = timedelta(minutes=get_settings().manual_cooldown_minutes)
    if repo and repo.last_analyzed_at and repo.last_analyzed_at > datetime.now(UTC) - cooldown:
        left = int((repo.last_analyzed_at + cooldown - datetime.now(UTC)).total_seconds() // 60) + 1
        raise HTTPException(429, f"повторный анализ доступен через {left} мин")
    if repo:
        running = session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.repo_id == repo.id,
            m.AnalysisRun.requested_by.is_(None), m.AnalysisRun.status.in_(["queued", "running"])))
        if running:
            return {"status": "already_running", "run_id": running.id}
    if not claim(session, repo.id, "default", trigger="manual", force_full=True):
        return {"status": "already_queued"}
    session.commit()
    try:
        analyze_repo.send(org, slug, "manual", None, True)
        mark_dispatched(session, repo.id)
        session.commit()
    except Exception:
        session.rollback()
        return {"status": "queued", "delivery": "retrying"}
    return {"status": "queued"}


# ----------------------------------------------------------------- отчёты и badge
@app.get("/api/v1/repos/{org}/{slug}/report.{fmt}", tags=["Отчёты"])
def repo_report(org: str, slug: str, fmt: Literal["md", "html", "pdf"], session: DB, request: Request) -> Response:
    from repohealth.reports.render import PdfUnavailable
    from repohealth.reports.store import get_or_build

    view = _view_or_404(session, org, slug, request)
    try:
        data, path = get_or_build(view, fmt)
    except PdfUnavailable as exc:
        raise HTTPException(501, f"PDF временно недоступен: {exc}") from exc
    media = {"md": "text/markdown; charset=utf-8", "html": "text/html; charset=utf-8", "pdf": "application/pdf"}[fmt]
    filename = f"repo-health-{org}-{slug}.{fmt}"
    return FileResponse(path, media_type=media, filename=filename)


@app.get("/badge/{org}/{slug}.svg", tags=["Отчёты"])
def badge(org: str, slug: str, session: DB, label: Annotated[str, Query(max_length=80)] = "repo health") -> Response:
    repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug,
                                              m.Repository.visibility == "public", m.Repository.is_active.is_(True)))
    if repo is not None:
        verify_public_repo(session, repo)
    current = repo is not None and session.scalar(select(eligible_score()).select_from(m.Repository).where(m.Repository.id == repo.id))
    svg = score_badge(repo.current_total if current else None, label=label,
                      link=f"{get_settings().public_base_url}/repo/{org}/{slug}")
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/badge/{org}/{slug}/{category}.svg", tags=["Отчёты"])
def badge_category(org: str, slug: str, category: str, session: DB) -> Response:
    if category not in CATEGORY_ORDER:
        raise HTTPException(404, f"неизвестная категория: {category}")
    repo = session.scalar(select(m.Repository).where(m.Repository.org_slug == org, m.Repository.slug == slug,
                                              m.Repository.visibility == "public", m.Repository.is_active.is_(True)))
    if repo is not None:
        verify_public_repo(session, repo)
    cat = ((repo.current_categories or {}).get(category) or {}) if repo else {}
    svg = category_badge(category, cat.get("score"), cat.get("status", "no_data"),
                         link=f"{get_settings().public_base_url}/repo/{org}/{slug}")
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})
