"""Клиент публичного REST API SourceCraft.

Ключевые свойства (см. ТЗ 4.1): keep-alive соединение на клиента, общий Redis-лимит запросов
для процессов сервиса, ретраи с экспоненциальной паузой на обрывы/429/5xx,
единая пагинация по page_token.
Сырые ответы не сохраняются, клиент возвращает dict/list.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from repohealth.logging import get_logger

log = get_logger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str = "", message: str = "", path: str = ""):
        super().__init__(f"HTTP {status} {code}: {message} ({path})")
        self.status, self.code, self.message, self.path = status, code, message, path


class AccessDenied(ApiError):
    """403: у токена нет права (например, src.repositories.listCIFlux на чужом репо)."""


class NotFound(ApiError):
    """404."""


class RateLimiter:
    """Token bucket, потокобезопасный."""

    def __init__(self, rps: float, burst: int | None = None):
        self.rate = max(rps, 0.1)
        self.capacity = burst or max(int(rps * 2), 1)
        self.tokens = float(self.capacity)
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            time.sleep(wait)


class RedisRateLimiter:
    """Shared pacing for service workers on different hosts/processes.

    Redis TIME is the clock so differing worker clocks cannot increase throughput.
    A token digest is used in the key; the credential itself never enters Redis.
    """

    _ACQUIRE = """
local clock = redis.call('TIME')
local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
local next_at = tonumber(redis.call('GET', KEYS[1]) or '0')
if now < next_at then return next_at - now end
redis.call('SET', KEYS[1], now + tonumber(ARGV[1]), 'PX', tonumber(ARGV[1]) * 4)
return 0
"""

    def __init__(self, token: str, rps: float, redis_url: str):
        import redis

        digest = hashlib.sha256(token.encode()).hexdigest()
        self.key = f"repohealth:sourcecraft:pace:{digest}"
        self.interval_ms = max(1, math.ceil(1000 / max(rps, 0.1)))
        self.redis = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)

    def acquire(self) -> None:
        from redis.exceptions import RedisError

        while True:
            try:
                wait_ms = self.redis.eval(self._ACQUIRE, 1, self.key, self.interval_ms)
            except RedisError as exc:
                raise ApiError(503, "rate_limiter_unavailable", "лимитер Redis недоступен", "rate_limiter") from exc
            if wait_ms <= 0:
                return
            time.sleep(wait_ms / 1000)

    def close(self) -> None:
        self.redis.close()


def service_limiter(token: str, rps: float, redis_url: str | None) -> RateLimiter | RedisRateLimiter:
    return RedisRateLimiter(token, rps, redis_url) if redis_url else shared_limiter(token, rps)


_SHARED_LIMITERS: dict[str, RateLimiter] = {}
_LIMITERS_LOCK = threading.Lock()


def shared_limiter(token: str, rps: float) -> RateLimiter:
    """Один лимитер на токен в процессе: иначе параллельные анализы суммарно превышают лимит API
    и начинают получать обрывы и повторы, что замедляет всех."""
    key = token[-12:]
    with _LIMITERS_LOCK:
        limiter = _SHARED_LIMITERS.get(key)
        if limiter is None or limiter.rate != max(rps, 0.1):
            limiter = RateLimiter(rps)
            _SHARED_LIMITERS[key] = limiter
        return limiter


@dataclass
class ClientStats:
    requests: int = 0
    retries: int = 0
    errors: int = 0
    seconds: float = 0.0


class SourceCraftClient:
    RETRY_STATUSES = {429, 500, 502, 503, 504}

    def __init__(
        self,
        token: str,
        base_url: str = "https://api.sourcecraft.tech",
        rps: float = 8.0,
        timeout: float = 60.0,
        max_retries: int = 6,
        limiter: RateLimiter | RedisRateLimiter | None = None,
        redis_url: str | None = None,
    ):
        if not token:
            raise ValueError("SourceCraft token is empty")
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self._owns_limiter = limiter is None
        self.limiter = limiter or service_limiter(token, rps, redis_url)
        self.stats = ClientStats()
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "SourceCraft-Repo-Health/0.1",
            },
            timeout=httpx.Timeout(timeout, connect=30.0),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=4, keepalive_expiry=120.0),
        )

    # --- низкоуровневое -------------------------------------------------
    def close(self) -> None:
        self._client.close()
        if self._owns_limiter and isinstance(self.limiter, RedisRateLimiter):
            self.limiter.close()

    def __enter__(self) -> SourceCraftClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET с лимитером и ретраями. Бросает ApiError/AccessDenied/NotFound."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self.limiter.acquire()
            t0 = time.monotonic()
            try:
                resp = self._client.get(path, params=params)
                self.stats.requests += 1
                self.stats.seconds += time.monotonic() - t0
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError as exc:
                        self.stats.errors += 1
                        raise ApiError(200, "invalid_json", f"API returned non-JSON response: {resp.text[:160]}", path) from exc
                if resp.status_code in self.RETRY_STATUSES and attempt < self.max_retries:
                    self._sleep(attempt, resp.headers.get("Retry-After"))
                    continue
                self.stats.errors += 1
                raise self._error(resp, path)
            except (httpx.TransportError, httpx.RemoteProtocolError) as exc:
                # Обрыв TLS/соединения — типичное поведение SourceCraft; переподключаемся и повторяем.
                last_exc = exc
                self.stats.retries += 1
                if attempt >= self.max_retries:
                    break
                self._sleep(attempt)
        self.stats.errors += 1
        raise ApiError(0, "transport", str(last_exc), path)

    def _sleep(self, attempt: int, retry_after: str | None = None) -> None:
        self.stats.retries += 1
        if retry_after and retry_after.isdigit():
            delay = float(retry_after)
        else:
            delay = min(30.0, 0.5 * (2**attempt)) + random.uniform(0, 0.3)
        time.sleep(delay)

    @staticmethod
    def _error(resp: httpx.Response, path: str) -> ApiError:
        code, message = "", resp.text[:300]
        try:
            body = resp.json()
            if isinstance(body, dict):
                code = str(body.get("error_code") or body.get("code") or "")
                raw_message = body.get("message") or body.get("details") or body.get("error") or message
                message = raw_message if isinstance(raw_message, str) else json.dumps(raw_message, ensure_ascii=False)[:300]
        except Exception:  # noqa: BLE001
            pass
        if resp.status_code == 403:
            return AccessDenied(403, code, message, path)
        if resp.status_code == 404:
            return NotFound(404, code, message, path)
        return ApiError(resp.status_code, code, message, path)

    def paginate(
        self, path: str, key: str, params: dict[str, Any] | None = None, page_size: int = 100, limit: int | None = None
    ) -> Iterator[dict[str, Any]]:
        """Итерирует элементы списка по next_page_token. limit — максимум элементов."""
        params = dict(params or {})
        params["page_size"] = page_size
        token: str | None = None
        seen_tokens: set[str] = set()
        yielded = 0
        while True:
            if token:
                if token in seen_tokens:
                    raise ApiError(200, "pagination_cycle", "API repeated a page token", path)
                seen_tokens.add(token)
                params["page_token"] = token
            data = self.get(path, params)
            for item in data.get(key, []) or []:
                yield item
                yielded += 1
                if limit is not None and yielded >= limit:
                    return
            token = data.get("next_page_token") or None
            if not token:
                return

    # --- типизированные методы ------------------------------------------
    def user(self) -> dict[str, Any]:
        return self.get("/user")

    def discover_public_repos(self, sort_by: str = "created_at", limit: int | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate("/repos", "repositories", {"sort_by": sort_by}, limit=limit)

    def public_repo_page(self, page_token: str | None = None, page_size: int = 100) -> tuple[list[dict[str, Any]], str | None]:
        """One catalog page, exposing the opaque continuation token for durable discovery."""
        params: dict[str, Any] = {"sort_by": "created_at", "page_size": page_size}
        if page_token:
            params["page_token"] = page_token
        data = self.get("/repos", params)
        return data.get("repositories", []) or [], data.get("next_page_token") or None

    def my_repos(self) -> Iterator[dict[str, Any]]:
        """Все доступные пользователю репозитории с постраничной загрузкой."""
        return self.paginate("/me/repos", "repositories")

    def org_repos(self, org: str, limit: int | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/orgs/{org}/repos", "repositories", limit=limit)

    def organization(self, org: str) -> dict[str, Any]:
        return self.get(f"/orgs/{org}")

    def project(self, org: str, slug: str) -> dict[str, Any]:
        return self.get(f"/orgs/{org}/projects/{slug}")

    def repo(self, org: str, slug: str) -> dict[str, Any]:
        return self.get(f"/repos/{org}/{slug}")

    def contributors(self, org: str, slug: str, limit: int = 200) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/contributors", "contributors", limit=limit)

    def branches(self, org: str, slug: str, limit: int | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/branches", "branches", limit=limit)

    def tags(self, org: str, slug: str, limit: int | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/tags", "tags", limit=limit)

    def tree(self, org: str, slug: str, revision: str | None = None, path: str | None = None,
             recursive: bool = True, max_pages: int = 100) -> tuple[list[dict[str, Any]], bool]:
        """Возвращает (записи, truncated). page_size ≤ 500 по ограничению API."""
        entries: list[dict[str, Any]] = []
        params: dict[str, Any] = {"recursive": "true" if recursive else "false", "page_size": 500}
        if revision:
            params["revision"] = revision
        if path:
            params["path"] = path
        token: str | None = None
        for _ in range(max_pages):
            if token:
                params["page_token"] = token
            data = self.get(f"/repos/{org}/{slug}/trees", params)
            entries.extend(data.get("trees", []) or [])
            token = data.get("next_page_token") or None
            if not token:
                return entries, False
        return entries, True

    def issues(self, org: str, slug: str, limit: int | None = None, filter_: str | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/issues", "issues", {"sort_by": "-created_at", "filter": filter_}, limit=limit)

    def issue_comments(self, org: str, slug: str, issue_slug: str, limit: int = 200) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/issues/{issue_slug}/comments", "issue_comments", limit=limit)

    def pulls(self, org: str, slug: str, limit: int | None = None) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/pulls", "pull_requests", {"sort_by": "-created_at"}, limit=limit)

    def pull_comments(self, org: str, slug: str, pr_slug: str, limit: int = 200) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/pulls/{pr_slug}/comments", "pull_request_comments", limit=limit)

    def pull_reviewers(self, org: str, slug: str, pr_slug: str) -> list[dict[str, Any]]:
        return list(self.paginate(f"/repos/{org}/{slug}/pulls/{pr_slug}/reviewers", "reviewers"))

    def merge_checks(self, org: str, slug: str, pr_slug: str) -> dict[str, Any]:
        return self.get(f"/repos/{org}/{slug}/pulls/{pr_slug}/merge-checks")

    def ci_runs(self, org: str, slug: str, limit: int = 100) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/cicd/runs", "runs", limit=limit)

    def ci_run(self, org: str, slug: str, run_slug: str) -> dict[str, Any]:
        return self.get(f"/repos/{org}/{slug}/cicd/runs/{run_slug}")

    def releases(self, org: str, slug: str, limit: int = 100) -> Iterator[dict[str, Any]]:
        return self.paginate(f"/repos/{org}/{slug}/releases", "releases", {"sort_by": "-created_at"}, limit=limit)
