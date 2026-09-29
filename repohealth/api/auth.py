"""Кабинет: вход через Яндекс ID и доступ к собственным репозиториям SourceCraft.

Как устроен доступ (см. ТЗ, раздел 9): Яндекс ID подтверждает личность, а данные SourceCraft читаются
персональным токеном пользователя. Обмен OAuth-токена Яндекса на IAM-токен Yandex Cloud для сторонних
приложений закрыт с 01.06.2026, поэтому PAT — штатный путь, а не обходной.

Токен пользователя шифруется (AES-GCM), не логируется и используется только в его собственных задачах.
"""
from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from repohealth.api.security import decrypt_token, encrypt_token
from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.db.session import get_sessionmaker
from repohealth.logging import get_logger
from repohealth.runtime_settings import runtime_get
from repohealth.sourcecraft.client import ApiError, SourceCraftClient

log = get_logger(__name__)
router = APIRouter(tags=["Кабинет"])

YANDEX_AUTH_URL = "https://oauth.yandex.ru/authorize"
YANDEX_TOKEN_URL = "https://oauth.yandex.ru/token"
YANDEX_INFO_URL = "https://login.yandex.ru/info"


def db() -> Session:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


DB = Annotated[Session, Depends(db)]


def current_user(request: Request, session: DB) -> m.User | None:
    user_id = request.session.get("user_id")
    return session.get(m.User, user_id) if user_id else None


def require_user(request: Request, session: DB) -> m.User:
    user = current_user(request, session)
    if user is None:
        raise HTTPException(401, "требуется вход через Яндекс ID")
    return user


CurrentUser = Annotated[m.User, Depends(require_user)]


def user_token(session: Session, user: m.User) -> str:
    cred = session.scalar(select(m.UserCredential).where(m.UserCredential.user_id == user.id).order_by(m.UserCredential.created_at.desc()))
    if cred is None:
        raise HTTPException(400, "не подключён персональный токен SourceCraft")
    cred.last_used_at = datetime.now(UTC)
    session.commit()
    return decrypt_token(cred.encrypted_token)


def redirect_uri() -> str:
    """Адрес возврата обязан указывать на API: именно здесь обрабатывается код авторизации.
    Он же вписывается в настройках приложения на oauth.yandex.ru."""
    return f"{get_settings().api_base_url}/auth/yandex/callback"


def oauth_credentials(session: Session | None = None) -> tuple[str, str, str]:
    s = get_settings()
    if s.yandex_oauth_client_id and s.yandex_oauth_client_secret:
        return s.yandex_oauth_client_id, s.yandex_oauth_client_secret, "server"
    close = False
    if session is None:
        session = get_sessionmaker()()
        close = True
    try:
        client_id = runtime_get(session, "yandex_oauth_client_id")
        client_secret = runtime_get(session, "yandex_oauth_client_secret")
        return client_id, client_secret, "service" if client_id and client_secret else "missing"
    finally:
        if close:
            session.close()


def oauth_configured(session: Session | None = None) -> bool:
    client_id, client_secret, _ = oauth_credentials(session)
    return bool(client_id and client_secret)


# ------------------------------------------------------------------ вход
@router.get("/auth/yandex/login")
def yandex_login(request: Request, session: DB) -> RedirectResponse:
    client_id, _, _ = oauth_credentials(session)
    if not client_id:
        raise HTTPException(503, "вход через Яндекс ID временно недоступен")
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    params = {
        "response_type": "code",
        "client_id": client_id,
        "state": state,
        "redirect_uri": redirect_uri(),
    }
    return RedirectResponse(f"{YANDEX_AUTH_URL}?{urlencode(params)}")


@router.get("/auth/yandex/callback")
def yandex_callback(request: Request, session: DB, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    front = get_settings().public_base_url
    if error:
        return RedirectResponse(f"{front}/cabinet?error={error}")
    if not code or state != request.session.get("oauth_state"):
        return RedirectResponse(f"{front}/cabinet?error=bad_state")
    request.session.pop("oauth_state", None)
    client_id, client_secret, _ = oauth_credentials(session)
    with httpx.Client(timeout=30) as http:
        token_res = http.post(YANDEX_TOKEN_URL, data={
            "grant_type": "authorization_code", "code": code,
            "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": redirect_uri(),
        })
        if token_res.status_code != 200:
            return RedirectResponse(f"{front}/cabinet?error=token_exchange")
        access = token_res.json().get("access_token", "")
        info = http.get(YANDEX_INFO_URL, headers={"Authorization": f"OAuth {access}"})
        if info.status_code != 200:
            return RedirectResponse(f"{front}/cabinet?error=userinfo")
        profile = info.json()
    yandex_id = str(profile.get("id"))
    user = session.scalar(select(m.User).where(m.User.yandex_id == yandex_id))
    if user is None:
        user = m.User(yandex_id=yandex_id)
        session.add(user)
    user.login = profile.get("login") or profile.get("default_email") or yandex_id
    user.display_name = profile.get("real_name") or profile.get("display_name") or user.login
    avatar = profile.get("default_avatar_id")
    user.avatar_url = (
        f"https://avatars.yandex.net/get-yapic/{avatar}/islands-75"
        if avatar and not profile.get("is_avatar_empty") else ""
    )
    session.commit()
    request.session["user_id"] = user.id
    log.info("auth.login", user_id=user.id, provider="yandex")
    return RedirectResponse(f"{front}/cabinet")


@router.post("/api/v1/auth/logout")
def logout(request: Request) -> dict:
    request.session.clear()
    return {"status": "ok"}


# ------------------------------------------------------------------ профиль и токен
class TokenBody(BaseModel):
    token: str = Field(min_length=10, description="Персональный токен доступа SourceCraft")


@router.get("/api/v1/me")
def me(request: Request, session: DB) -> dict:
    user = current_user(request, session)
    if user is None:
        return {"authenticated": False, "oauth_configured": oauth_configured(session)}
    cred = session.scalar(select(m.UserCredential).where(m.UserCredential.user_id == user.id))
    return {
        "authenticated": True,
        "oauth_configured": oauth_configured(session),
        "user": {"id": user.id, "login": user.login, "display_name": user.display_name, "avatar_url": user.avatar_url,
                 "sourcecraft_username": user.sourcecraft_username},
        "token_connected": cred is not None,
        "token_last_used": cred.last_used_at if cred else None,
    }


@router.post("/api/v1/me/token")
def connect_token(request: Request, session: DB, user: CurrentUser, body: Annotated[TokenBody, Body()]) -> dict:
    """Проверяет токен обращением к SourceCraft и сохраняет его в зашифрованном виде."""
    s = get_settings()
    try:
        with SourceCraftClient(body.token.strip(), s.sc_api_base, s.sc_rate_limit_rps, redis_url=s.redis_url) as client:
            profile = client.user()
    except ApiError as exc:
        raise HTTPException(400, f"SourceCraft не принял токен: {exc.message or exc.code or exc.status}") from exc
    session.query(m.UserCredential).filter(m.UserCredential.user_id == user.id).delete()
    session.add(m.UserCredential(user_id=user.id, provider="sourcecraft_pat", encrypted_token=encrypt_token(body.token.strip())))
    user.sourcecraft_username = profile.get("username")
    session.commit()
    log.info("auth.token_connected", user_id=user.id, sourcecraft_username=user.sourcecraft_username)
    return {"status": "ok", "sourcecraft_username": user.sourcecraft_username, "display_name": profile.get("display_name")}


@router.delete("/api/v1/me/token")
def disconnect_token(session: DB, user: CurrentUser) -> dict:
    session.query(m.UserCredential).filter(m.UserCredential.user_id == user.id).delete()
    session.commit()
    return {"status": "ok"}


# ------------------------------------------------------------------ свои репозитории
@router.get("/api/v1/me/repos")
def my_repos(session: DB, user: CurrentUser) -> list[dict]:
    """Репозитории, доступные пользователю по его токену SourceCraft."""
    token = user_token(session, user)
    s = get_settings()
    try:
        with SourceCraftClient(token, s.sc_api_base, s.sc_rate_limit_rps, redis_url=s.redis_url) as client:
            repos = list(client.my_repos())
    except ApiError as exc:
        log.warning("auth.repos_unavailable", user_id=user.id, status=exc.status, code=exc.code)
        if exc.status in (401, 403):
            raise HTTPException(403, "SourceCraft отклонил доступ. Проверьте права или подключите токен заново.") from exc
        raise HTTPException(502, "SourceCraft не вернул список репозиториев. Попробуйте обновить позже.") from exc
    known = {r.id: r for r in session.scalars(select(m.Repository).where(m.Repository.id.in_([x["id"] for x in repos])))} if repos else {}
    personal_runs: dict[str, m.AnalysisRun] = {}
    personal_scores: dict[str, m.Score] = {}
    if known:
        for run in session.scalars(select(m.AnalysisRun).where(
            m.AnalysisRun.repo_id.in_(known), m.AnalysisRun.requested_by == user.id,
            m.AnalysisRun.score_id.is_not(None)).order_by(m.AnalysisRun.finished_at.desc())):
            personal_runs.setdefault(run.repo_id, run)
        personal_scores = {s.id: s for s in session.scalars(select(m.Score).where(
            m.Score.id.in_([run.score_id for run in personal_runs.values()]))) } if personal_runs else {}
    out = []
    for raw in repos:
        row = known.get(raw["id"])
        own_run = personal_runs.get(raw["id"])
        own_score = personal_scores.get(own_run.score_id) if own_run else None
        is_public = raw.get("visibility") == "public"
        out.append({
            "id": raw["id"], "org": raw["organization"]["slug"], "slug": raw["slug"],
            "full_name": f"{raw['organization']['slug']}/{raw['slug']}",
            "visibility": raw.get("visibility"), "description": raw.get("description") or "",
            "language": (raw.get("language") or {}).get("name"), "is_empty": bool(raw.get("is_empty")),
            "last_updated": raw.get("last_updated"),
            "total": own_score.total if own_score else (row.current_total if row and is_public else None),
            "last_analyzed_at": own_run.finished_at if own_run else (row.last_analyzed_at if row and is_public else None),
        })
    return sorted(out, key=lambda x: (x["visibility"] != "public", x["full_name"]))


@router.post("/api/v1/me/repos/{org}/{slug}/analyze")
def analyze_my_repo(org: str, slug: str, session: DB, user: CurrentUser) -> dict:
    """Анализ собственного репозитория токеном пользователя. Приватные результаты видны только владельцу."""
    from repohealth.worker.tasks import analyze_repo_for_user

    cred = session.scalar(select(m.UserCredential).where(m.UserCredential.user_id == user.id))
    if cred is None:
        raise HTTPException(400, "не подключён персональный токен SourceCraft")
    token = decrypt_token(cred.encrypted_token)
    s = get_settings()
    try:
        with SourceCraftClient(token, s.sc_api_base, s.sc_rate_limit_rps, redis_url=s.redis_url) as client:
            raw = client.repo(org, slug)
    except ApiError as exc:
        if exc.status in (401, 403, 404):
            raise HTTPException(403, "репозиторий не найден или недоступен по вашему токену") from exc
        raise HTTPException(502, "SourceCraft не ответил. Попробуйте запустить анализ позже.") from exc
    if raw.get("is_empty"):
        raise HTTPException(400, "пустой репозиторий нельзя анализировать")
    analyze_repo_for_user.send(org, slug, user.id, cred.id)
    log.info("analysis.user_requested", user_id=user.id, repo=f"{org}/{slug}", visibility=raw.get("visibility"))
    return {"status": "queued", "repo": f"{org}/{slug}", "visibility": raw.get("visibility")}


@router.get("/api/v1/me/analyses")
def my_analyses(session: DB, user: CurrentUser) -> list[dict]:
    rows = session.execute(
        select(m.PrivateAnalysis, m.AnalysisRun, m.Repository, m.Score)
        .join(m.AnalysisRun, m.AnalysisRun.id == m.PrivateAnalysis.run_id)
        .join(m.Repository, m.Repository.id == m.PrivateAnalysis.repo_id)
        .outerjoin(m.Score, m.Score.id == m.AnalysisRun.score_id)
        .where(m.PrivateAnalysis.user_id == user.id)
        .order_by(m.AnalysisRun.created_at.desc()).limit(50)
    ).all()
    result = []
    for _, run, repo, score in rows:
        if repo.visibility != "public" and not _current_sourcecraft_access(session, user, repo):
            continue
        result.append({
            "run_id": run.id, "repo": f"{repo.org_slug}/{repo.slug}", "visibility": repo.visibility,
            "status": run.status, "finished_at": run.finished_at, "total": score.total if score else None,
        })
    return result


@router.post("/api/v1/me/repos/{org}/{slug}/security-upload")
async def upload_security(org: str, slug: str, session: DB, user: CurrentUser, file: Annotated[UploadFile, File()]) -> dict:
    """Загрузка выгрузки AppSec SourceCraft (SARIF или SBOM SPDX) для репозитория, к которому есть доступ."""
    from repohealth.security_import import parse_upload

    cred = session.scalar(select(m.UserCredential).where(m.UserCredential.user_id == user.id))
    if cred is None:
        raise HTTPException(400, "не подключён персональный токен SourceCraft")
    s = get_settings()
    try:
        with SourceCraftClient(decrypt_token(cred.encrypted_token), s.sc_api_base, s.sc_rate_limit_rps,
                               redis_url=s.redis_url) as client:
            raw = client.repo(org, slug)
    except ApiError as exc:
        if exc.status in (401, 403, 404):
            raise HTTPException(403, "репозиторий не найден или недоступен по вашему токену") from exc
        raise HTTPException(502, "SourceCraft не ответил. Попробуйте позже.") from exc
    if raw.get("visibility") == "public":
        raise HTTPException(400, "загрузка SARIF/SBOM для публичного рейтинга отключена: пользовательский файл нельзя проверить как результат AppSec SourceCraft")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "файл больше 20 МБ")
    try:
        kind, parsed = parse_upload(file.filename or "upload.json", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    repo = session.get(m.Repository, raw["id"])
    if repo is None:
        raise HTTPException(404, "репозиторий ещё не проанализирован: запустите анализ, затем загрузите выгрузку")
    session.add(m.SecurityUpload(repo_id=repo.id, user_id=user.id, kind=kind, parsed_summary=parsed))
    session.commit()
    log.info("security.upload", user_id=user.id, repo=f"{org}/{slug}", kind=kind, findings=len(parsed.get("findings", [])))
    return {"status": "ok", "kind": kind, "findings": len(parsed.get("findings", [])), "counts": parsed.get("counts", {}),
            "hint": "запустите повторный анализ, чтобы учесть данные в категории «Безопасность»"}


def _current_sourcecraft_access(session: Session, user: m.User, repo: m.Repository) -> bool:
    """Check current access, since a past analysis does not prove that rights still exist."""
    cred = session.scalar(select(m.UserCredential).where(m.UserCredential.user_id == user.id))
    if cred is None:
        return False
    settings = get_settings()
    try:
        with SourceCraftClient(decrypt_token(cred.encrypted_token), settings.sc_api_base, settings.sc_rate_limit_rps,
                               redis_url=settings.redis_url) as client:
            current = client.repo(repo.org_slug, repo.slug)
    except ApiError as exc:
        if exc.status in (401, 403, 404):
            return False
        raise HTTPException(503, "проверка прав SourceCraft временно недоступна") from exc
    return current.get("id") == repo.id


def visibility_guard(request: Request, session: Session, repo: m.Repository) -> None:
    """Private data requires both a personal analysis and current SourceCraft access."""
    if repo.visibility == "public" and repo.is_active:
        from repohealth.public_visibility import verify_public_repo

        try:
            verify_public_repo(session, repo)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # The repository just became private: continue with personal
            # ownership and live access checks in this same request.
        else:
            return
    user = current_user(request, session)
    if user is None:
        raise HTTPException(404, "репозиторий не найден в индексе сервиса")
    owned = session.scalar(select(m.PrivateAnalysis).where(m.PrivateAnalysis.repo_id == repo.id, m.PrivateAnalysis.user_id == user.id))
    if owned is None:
        raise HTTPException(404, "репозиторий не найден в индексе сервиса")
    if not _current_sourcecraft_access(session, user, repo):
        raise HTTPException(404, "репозиторий не найден в индексе сервиса")
