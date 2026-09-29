"""Targeted README consistency check against facts from one saved public snapshot."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx

from repohealth.collectors.files import README_NAMES
from repohealth.config import Settings

LICENSE_NAMES = ("MIT", "Apache-2.0", "GPL-3.0", "BSD-3-Clause", "MPL-2.0")


def _fact(view: dict[str, Any], key: str) -> dict[str, Any] | None:
    return next((item for item in (view.get("snapshot") or {}).get("facts") or [] if item.get("key") == key), None)


def _readme_path(view: dict[str, Any]) -> str | None:
    fact = _fact(view, "files.readme")
    if not fact or not (fact.get("value") or {}).get("present"):
        return None
    name = unquote(urlsplit(fact.get("url") or "").path.rsplit("/", 1)[-1])
    return name if name in README_NAMES else None


def check_claims(text: str, view: dict[str, Any]) -> list[dict[str, str]]:
    """Only explicit, narrow signals. A mismatch is a prompt to inspect, never a verdict of dishonesty."""
    checks: list[dict[str, str]] = []
    facts = {key: _fact(view, key) for key in ("files.license", "files.ci_config", "code.test_files")}
    coverage = (view.get("snapshot") or {}).get("coverage") or {}
    readme_url = (_fact(view, "files.readme") or {}).get("url") or view["repository"]["web_url"]

    license_claim = next((name for name in LICENSE_NAMES if re.search(rf"\b{re.escape(name)}\b", text, re.I)), None)
    if license_claim and coverage.get("files", {}).get("status") == "ok" and facts["files.license"]:
        observed = (facts["files.license"]["value"] or {}).get("spdx")
        checks.append({"id": "license", "title": "Лицензия", "status": "confirmed" if observed == license_claim else "review",
                       "claim": f"README упоминает {license_claim}.",
                       "observation": f"В репозитории распознана {observed}." if observed else "Распознанная лицензия не найдена.",
                       "url": facts["files.license"].get("url") or readme_url})

    test_claim = re.search(r"\b(pytest|npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+test|go\s+test|cargo\s+test|mvn\s+test|gradle\s+test)\b", text, re.I)
    if test_claim and coverage.get("code", {}).get("status") == "ok" and facts["code.test_files"]:
        observed = facts["code.test_files"]["value"]
        if isinstance(observed, int):
            checks.append({"id": "tests", "title": "Тесты", "status": "confirmed" if observed > 0 else "review",
                           "claim": f"README приводит команду {test_claim.group(0)}.",
                           "observation": f"В снимке найдено тестовых файлов: {observed}.",
                           "url": facts["code.test_files"].get("url") or readme_url})

    ci_claim = re.search(r"\.sourcecraft/ci\.yaml|(?:badge|shields\.io)[^\n)]{0,100}(?:build|pipeline|ci)", text, re.I)
    if ci_claim and coverage.get("files", {}).get("status") == "ok" and facts["files.ci_config"]:
        observed = facts["files.ci_config"]["value"]
        if isinstance(observed, bool):
            checks.append({"id": "ci", "title": "CI", "status": "confirmed" if observed else "review",
                           "claim": "README ссылается на SourceCraft CI или показывает бейдж сборки.",
                           "observation": "Конфигурация SourceCraft CI найдена." if observed else
                                          "Конфигурация SourceCraft CI не найдена; возможна внешняя система CI.",
                           "url": facts["files.ci_config"].get("url") or readme_url})
    return checks


def check_readme(view: dict[str, Any], settings: Settings) -> dict[str, Any]:
    snapshot = view.get("snapshot") or {}
    sha = ((snapshot.get("sections") or {}).get("meta") or {}).get("head_sha")
    path = _readme_path(view)
    if not path:
        return {"status": "unavailable", "detail": "В сохранённом снимке нет доступного README."}
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return {"status": "unavailable", "detail": "В снимке нет SHA коммита для сопоставления файлов."}
    repo = view["repository"]
    url = (f"{settings.sc_raw_base.rstrip('/')}/raw/{quote(repo['org'], safe='')}/"
           f"{quote(repo['slug'], safe='')}/{sha}/{quote(path, safe='')}")
    try:
        response = httpx.get(url, timeout=12.0, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPError:
        return {"status": "unavailable", "detail": "README на сохранённом коммите сейчас недоступен."}
    if len(response.content) > 128_000:
        return {"status": "unavailable", "detail": "README слишком велик для быстрой проверки."}
    checks = check_claims(response.content.decode("utf-8", errors="replace"), view)
    return {"status": "ready", "snapshot_at": snapshot.get("collected_at"),
            "readme_url": (_fact(view, "files.readme") or {}).get("url"),
            "checks": checks, "review_count": sum(item["status"] == "review" for item in checks),
            "note": "Проверены только явные заявления о лицензии, тестах и CI. Совпадение не подтверждает "
                    "качество всей документации; несовпадение требует ручной проверки."}
