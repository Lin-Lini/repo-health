"""Чтение отдельных файлов публичного репозитория через raw.sourcecraft.tech (без авторизации, по sha коммита)."""
from __future__ import annotations

import time

import httpx

_client: httpx.Client | None = None


def _get_client(base: str) -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=base, timeout=60.0, limits=httpx.Limits(max_connections=4, keepalive_expiry=120.0))
    return _client


def fetch_raw(org: str, slug: str, sha: str, path: str, base: str = "https://raw.sourcecraft.tech",
              max_bytes: int = 512_000, retries: int = 4) -> bytes | None:
    """Возвращает содержимое файла или None, если файла нет (404). Обрывы соединения повторяются."""
    url = f"/raw/{org}/{slug}/{sha}/{path}"
    for attempt in range(retries + 1):
        try:
            resp = _get_client(base).get(url)
            if resp.status_code == 404:
                return None
            if resp.status_code == 200:
                return resp.content[:max_bytes]
            if attempt < retries:
                time.sleep(0.5 * 2**attempt)
                continue
            return None
        except httpx.TransportError:
            if attempt >= retries:
                return None
            time.sleep(0.5 * 2**attempt)
    return None
