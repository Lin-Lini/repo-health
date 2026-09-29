"""Рендеринг отчётов: Markdown, HTML и PDF из одной view-model."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from repohealth.format import fmt_value
from repohealth.views import CATEGORY_ORDER

TEMPLATES = Path(__file__).with_name("templates")

CATEGORY_TITLES = {
    "security": "Безопасность", "code_health": "Состояние кода", "activity": "Активность",
    "docs": "Документация", "ci": "CI/CD", "issues": "Issues",
}
SOURCE_TITLES = {
    "issues": "Issues", "pulls": "Pull requests", "ci": "CI/CD", "releases": "Релизы и теги",
    "tree": "Дерево файлов", "files": "Ключевые файлы", "git": "История git", "code": "Содержимое кода",
    "security": "AppSec SourceCraft",
}
COVERAGE_TITLES = {
    "ok": "собрано", "partial": "собрано частично", "not_applicable": "нет таких данных",
    "access_restricted": "нет доступа", "unavailable": "источник недоступен",
}
KIND_TITLES = {"full": "полный", "light": "облегчённый (без клонирования)", "empty": "пустой репозиторий", None: "—"}


def _dt(value: Any, date_only: bool = False) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    if not isinstance(value, datetime):
        return str(value)
    return value.strftime("%d.%m.%Y") if date_only else value.strftime("%d.%m.%Y %H:%M UTC")


def _score_class(value: Any) -> str:
    if value is None:
        return "nodata"
    return "good" if value >= 70 else "warn" if value >= 40 else "bad"


def _short(value: Any, limit: int = 90) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, dict | list):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _reactions(value: Any) -> str:
    count = int(value or 0)
    if count % 10 == 1 and count % 100 != 11:
        noun = "реакция"
    elif count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        noun = "реакции"
    else:
        noun = "реакций"
    return f"{count} {noun}"


@lru_cache
def _env(html: bool) -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=html, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.filters["dt"] = _dt
    env.filters["fmt"] = fmt_value
    env.filters["short"] = _short
    env.filters["score_class"] = _score_class
    env.filters["cov"] = lambda s: COVERAGE_TITLES.get(s, s)
    env.filters["cat_comment"] = _category_comment
    env.filters["reactions"] = _reactions
    return env


def _category_comment(cat: dict[str, Any]) -> str:
    """Короткое пояснение к оценке категории: самая слабая метрика с данными."""
    if cat.get("gates"):
        applied = [g["title"] for g in cat["gates"] if g.get("applied")]
        if applied:
            return applied[0]
    metrics = [m for m in cat.get("metrics", []) if m.get("has_data") and m.get("weight", 0) >= 2]
    if not metrics:
        return ""
    worst = min(metrics, key=lambda m: m["norm"])
    if worst["norm"] >= 0.8:
        best = max(metrics, key=lambda m: m["norm"])
        return f"{best['title']}: {fmt_value(best['raw'], best['unit'], best.get('display', 'plain'))}"
    return f"{worst['title']}: {fmt_value(worst['raw'], worst['unit'], worst.get('display', 'plain'))}"


def _context(view: dict[str, Any]) -> dict[str, Any]:
    snap = view.get("snapshot") or {}
    coverage = [(SOURCE_TITLES.get(k, k), v) for k, v in sorted((snap.get("coverage") or {}).items(),
                                                                key=lambda kv: list(SOURCE_TITLES).index(kv[0]) if kv[0] in SOURCE_TITLES else 99)]
    facts = [f for f in (snap.get("facts") or []) if f.get("value") is not None]
    return {
        "v": view, "facts": facts, "coverage": coverage, "category_titles": CATEGORY_TITLES,
        "category_order": CATEGORY_ORDER, "generated_at": datetime.now(UTC),
        "kind_title": KIND_TITLES.get(view["repository"].get("analysis_kind"), "—"),
    }


def render_markdown(view: dict[str, Any]) -> str:
    return _env(False).get_template("report.md.j2").render(**_context(view))


def render_html(view: dict[str, Any]) -> str:
    return _env(True).get_template("report.html.j2").render(**_context(view))


class PdfUnavailable(RuntimeError):
    """Chromium для рендеринга PDF не установлен: pip install playwright && playwright install chromium."""


def render_pdf(view: dict[str, Any]) -> bytes:
    html = render_html(view)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise PdfUnavailable(str(exc)) from exc
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            return page.pdf(format="A4", print_background=True,
                            margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
        finally:
            browser.close()
