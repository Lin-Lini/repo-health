"""Публичный MCP: только чтение уже рассчитанных результатов через REST API.

Здесь нет токенов SourceCraft, прямого доступа к БД или инструмента запуска анализа.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

API_BASE = os.environ.get("MCP_API_BASE", "http://127.0.0.1:8000").rstrip("/")
SITE_DOMAIN = os.environ.get("MCP_SITE_DOMAIN", "localhost")
mcp = MCPServer(
    "Repo Health Score",
    description="Факты, оценки и рекомендации по публичным репозиториям SourceCraft. Только чтение; Score не пересчитывается.",
)


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    with httpx.Client(base_url=API_BASE, timeout=12.0, follow_redirects=False) as client:
        response = client.get(path, params=params)
        response.raise_for_status()
        return response.json()


def _post(path: str, data: dict[str, Any]) -> Any:
    with httpx.Client(base_url=API_BASE, timeout=12.0, follow_redirects=False) as client:
        response = client.post(path, json=data)
        response.raise_for_status()
        return response.json()


def _path(org: str, slug: str) -> str:
    if not org or not slug or any("/" in item or ".." in item for item in (org, slug)):
        raise ValueError("Укажите организацию и название репозитория отдельно")
    from urllib.parse import quote

    return f"/api/v1/repos/{quote(org, safe='')}/{quote(slug, safe='')}"


@mcp.tool(description="Найти публичные репозитории SourceCraft по имени и получить их текущие Score.")
def search_repositories(query: str, limit: int = 10) -> list[dict[str, Any]]:
    rows = _get("/api/v1/leaderboard", {"q": query[:120], "page_size": max(1, min(limit, 20)), "include_unscored": "true"})
    return [{"name": row["full_name"], "score": row["total"], "confidence": row["confidence"],
             "url": row["web_url"]} for row in rows]


@mcp.tool(description="Получить Score, охват данных, категории и ближайшие рекомендации публичного репозитория.")
def get_repo_health(org: str, slug: str) -> dict[str, Any]:
    view = _get(_path(org, slug))
    return {"repository": view["repository"]["full_name"], "score": view["score"],
            "categories": [{"id": c["id"], "title": c["title"], "score": c["score"],
                            "status": c["status"], "reason": c["reason"]} for c in view["categories"]],
            "recommendations": [{"title": r["title"], "action": r["action"],
                                 "expected_delta": r["expected_delta"]} for r in view["recommendations"][:5]],
            "collected_at": (view["snapshot"] or {}).get("collected_at")}


@mcp.tool(description="Показать сохранённые факты и ссылки на источники для конкретной метрики.")
def get_metric_evidence(org: str, slug: str, metric_id: str) -> dict[str, Any]:
    view = _get(_path(org, slug))
    metric = next((metric for category in view["categories"] for metric in category["metrics"]
                   if metric["id"] == metric_id), None)
    if metric is None:
        raise ValueError("Метрика не найдена в текущем Score")
    keys = set(metric.get("evidence") or [])
    facts = [fact for fact in (view.get("snapshot") or {}).get("facts") or [] if fact.get("key") in keys]
    return {"metric": {"id": metric["id"], "title": metric["title"], "raw": metric["raw"],
                       "weight": metric["weight"], "contribution": metric["contribution"]},
            "facts": facts[:20], "collected_at": (view.get("snapshot") or {}).get("collected_at")}


@mcp.tool(description="Получить историю Score публичного репозитория за указанное число дней.")
def get_score_history(org: str, slug: str, days: int = 90) -> dict[str, Any]:
    return _get(_path(org, slug) + "/history", {"days": max(1, min(days, 730))})


@mcp.tool(description="Сравнить от двух до пяти публичных репозиториев по общей базе доступных категорий.")
def compare_repositories(repositories: list[str]) -> dict[str, Any]:
    if not 2 <= len(repositories) <= 5:
        raise ValueError("Нужно от двух до пяти репозиториев")
    for name in repositories:
        if len(name.split("/")) != 2:
            raise ValueError("Используйте формат организация/репозиторий")
    return _get("/api/v1/compare", {"repos": ",".join(repositories)})


@mcp.tool(description="Смоделировать выполнение рекомендаций на сохранённом снимке без записи изменений.")
def simulate_recommendations(org: str, slug: str, rule_ids: list[str]) -> dict[str, Any]:
    if len(rule_ids) > 10:
        raise ValueError("Не больше десяти рекомендаций за один запрос")
    return _post(_path(org, slug) + "/whatif", {"rule_ids": rule_ids})


@mcp.tool(description="Получить версию методики, веса категорий и определения метрик Score.")
def get_methodology() -> dict[str, Any]:
    data = _get("/api/v1/methodology")
    method = data["methodology"]
    return {"version": method["version"], "categories": method["categories"], "metrics": method["metrics"]}


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8001,
            stateless_http=True, json_response=True,
            transport_security=TransportSecuritySettings(
                allowed_hosts=[SITE_DOMAIN, f"{SITE_DOMAIN}:443", "localhost:8001", "127.0.0.1:8001"],
                allowed_origins=[f"https://{SITE_DOMAIN}", "http://localhost:3000"],
            ))
