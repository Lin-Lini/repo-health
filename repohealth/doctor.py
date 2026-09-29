"""Deployment and demo readiness checks for Repo Health."""
from __future__ import annotations

import importlib.util
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import create_engine, select

from repohealth.config import Settings, get_settings
from repohealth.db.session import get_sessionmaker
from repohealth.runtime_settings import runtime_get, sourcecraft_pat_configured, sourcecraft_service_token


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    status: str
    message: str
    action: str = ""


def run_doctor(
    *,
    production: bool = False,
    network: bool = False,
    include_db: bool = True,
    include_redis: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return redacted readiness diagnostics.

    `production=True` treats generated secrets, localhost URLs and missing OAuth
    as hard failures. `network=True` additionally validates that the token can
    read the public repository catalog; this is intentionally opt-in so readiness
    can run often.
    """
    s = settings or get_settings()
    checks: list[Check] = []

    checks.append(_service_token_check(s, production))
    checks.append(_stable_secret("session_secret", "Секрет сессий", bool(s.session_secret), "SESSION_SECRET", production))
    checks.append(_stable_secret("token_encryption_key", "Ключ шифрования токенов", bool(s.token_encryption_key), "TOKEN_ENCRYPTION_KEY", production))
    checks.append(_url_check("public_base_url", "Публичный URL", s.public_base_url, production))
    checks.append(_url_check("api_base_url", "API URL", s.api_base_url, production))
    checks.append(_oauth_check(s, production))
    checks.append(_workdir_check(Path(s.workdir)))
    checks.append(_methodology_check())
    checks.append(_pdf_check())
    if include_db:
        checks.append(_db_check(s.database_url))
    if include_redis:
        checks.append(_redis_check(s.redis_url))
    if network:
        checks.append(_sourcecraft_check(s))

    counts = {status: sum(1 for c in checks if c.status == status) for status in ("ok", "warn", "fail")}
    overall = "fail" if counts["fail"] else "degraded" if counts["warn"] else "ready"
    return {
        "status": overall,
        "mode": "production" if production else "development",
        "checks": [asdict(c) for c in checks],
        "summary": counts,
    }


def format_doctor(result: dict[str, Any]) -> str:
    marks = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}
    lines = [f"Repo Health doctor: {result['status']} ({result['mode']})"]
    for check in result["checks"]:
        line = f"[{marks.get(check['status'], check['status']).ljust(4)}] {check['title']}: {check['message']}"
        if check.get("action"):
            line += f" | {check['action']}"
        lines.append(line)
    return "\n".join(lines)


def _required_secret(check_id: str, title: str, present: bool, env_name: str) -> Check:
    if present:
        return Check(check_id, title, "ok", "задан")
    return Check(check_id, title, "fail", "не задан", f"заполните {env_name}")


def _service_token_check(s: Settings, production: bool = False) -> Check:
    if s.sourcecraft_api_token or s.sourcecraft_pat or (not production and sourcecraft_pat_configured(settings=s)):
        return Check("sourcecraft_pat", "SourceCraft API", "ok", "подключён")
    return Check("sourcecraft_pat", "SourceCraft API", "fail" if production else "warn", "не подключён",
                 "администратор должен задать SOURCECRAFT_API_TOKEN или SOURCECRAFT_PAT в окружении сервера")


def _stable_secret(check_id: str, title: str, present: bool, env_name: str, production: bool) -> Check:
    if present:
        return Check(check_id, title, "ok", "задан")
    status = "fail" if production else "warn"
    return Check(check_id, title, status, "будет сгенерирован на время процесса", f"задайте постоянный {env_name}")


def _url_check(check_id: str, title: str, value: str, production: bool) -> Check:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return Check(check_id, title, "fail", f"некорректный URL: {value}", "укажите полный http(s)-адрес")
    host = parsed.hostname or ""
    if production and (host in {"localhost", "127.0.0.1"} or parsed.scheme != "https"):
        return Check(check_id, title, "fail", value, "для сервера нужен внешний HTTPS-домен")
    if host in {"localhost", "127.0.0.1"}:
        return Check(check_id, title, "warn", value, "для публичного запуска замените на домен")
    return Check(check_id, title, "ok", value)


def _oauth_check(s: Settings, production: bool = False) -> Check:
    configured = bool(s.yandex_oauth_client_id and s.yandex_oauth_client_secret)
    if not configured and not production:
        try:
            session = get_sessionmaker()()
            try:
                configured = bool(runtime_get(session, "yandex_oauth_client_id") and runtime_get(session, "yandex_oauth_client_secret"))
            finally:
                session.close()
        except Exception:  # noqa: BLE001
            configured = False
    if configured:
        return Check("yandex_oauth", "Яндекс ID", "ok", "настроен")
    return Check("yandex_oauth", "Яндекс ID", "fail" if production else "warn", "не настроен",
                 "администратор должен задать YANDEX_OAUTH_CLIENT_ID и YANDEX_OAUTH_CLIENT_SECRET на сервере")


def _workdir_check(path: Path) -> Check:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".repohealth-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        return Check("workdir", "Рабочая директория", "fail", str(exc), "проверьте WORKDIR и права записи")
    return Check("workdir", "Рабочая директория", "ok", str(path))


def _methodology_check() -> Check:
    try:
        from repohealth.methodology.engine import load_methodology

        methodology = load_methodology()
        categories = methodology.get("categories", {})
        weight_sum = sum(int(c.get("weight", 0)) for c in categories.values())
        if set(categories) != {"security", "code_health", "activity", "docs", "ci", "issues"}:
            return Check("methodology", "Методика", "fail", "набор категорий отличается от ТЗ")
        if weight_sum != 100:
            return Check("methodology", "Методика", "fail", f"сумма весов {weight_sum}, ожидается 100")
    except Exception as exc:  # noqa: BLE001
        return Check("methodology", "Методика", "fail", str(exc), "проверьте methodology.yaml")
    return Check("methodology", "Методика", "ok", f"v{methodology.get('version')}, 6 категорий, веса 100")


def _pdf_check() -> Check:
    if importlib.util.find_spec("playwright") is None:
        return Check("pdf", "PDF-отчёты", "warn", "Playwright не установлен", "установите extra [pdf] и Chromium")
    return Check("pdf", "PDF-отчёты", "ok", "Playwright доступен")


def _db_check(database_url: str) -> Check:
    try:
        engine = create_engine(database_url, pool_pre_ping=True, future=True)
        with engine.connect() as conn:
            conn.execute(select(1))
        engine.dispose()
    except Exception as exc:  # noqa: BLE001
        return Check("database", "PostgreSQL", "fail", str(exc), "проверьте DATABASE_URL и доступность БД")
    return Check("database", "PostgreSQL", "ok", "соединение установлено")


def _redis_check(redis_url: str) -> Check:
    try:
        import redis

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
    except Exception as exc:  # noqa: BLE001
        return Check("redis", "Redis", "fail", str(exc), "проверьте REDIS_URL и доступность Redis")
    return Check("redis", "Redis", "ok", "pong")


def _sourcecraft_check(s: Settings) -> Check:
    token = sourcecraft_service_token(settings=s)
    if not token:
        return Check("sourcecraft_api", "SourceCraft API", "fail", "токен не подключён", "задайте SOURCECRAFT_API_TOKEN или SOURCECRAFT_PAT на сервере")
    try:
        from repohealth.sourcecraft.client import SourceCraftClient

        with SourceCraftClient(token, s.sc_api_base, s.sc_rate_limit_rps) as client:
            # Authentication alone does not prove the scope required by discovery.
            # This is the same endpoint the scheduler uses, with only one row.
            repos, _ = client.public_repo_page(page_size=1)
            if not isinstance(repos, list):
                raise ValueError("SourceCraft вернул некорректный список репозиториев")
    except Exception as exc:  # noqa: BLE001
        return Check("sourcecraft_api", "SourceCraft API", "fail", str(exc),
                     "проверьте токен и право чтения открытого каталога SourceCraft")
    return Check("sourcecraft_api", "SourceCraft API", "ok", "чтение публичного каталога подтверждено")
