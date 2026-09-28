"""Разбор выгрузок AppSec SourceCraft: SARIF (SAST, secret scanning) и SBOM (SPDX).

Собственного сканирования нет: сервис только читает результаты, полученные из SourceCraft.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

LEVEL_TO_SEVERITY = {"error": "high", "warning": "medium", "note": "low", "none": "low"}
SECRET_HINTS = ("secret", "credential", "password", "token", "api-key", "apikey", "private-key")


def _severity_from_rule(rule: dict[str, Any], level: str) -> str:
    props = rule.get("properties") or {}
    raw = props.get("security-severity") or props.get("securitySeverity")
    if raw is not None:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = None
        if value is not None:
            return "critical" if value >= 9.0 else "high" if value >= 7.0 else "medium" if value >= 4.0 else "low"
    tags = [str(t).lower() for t in (props.get("tags") or [])]
    if any("critical" in t for t in tags):
        return "critical"
    return LEVEL_TO_SEVERITY.get(level, "medium")


def _kind(tool_name: str, rule_id: str, tags: list[str]) -> str:
    haystack = f"{tool_name} {rule_id} {' '.join(tags)}".lower()
    if any(h in haystack for h in SECRET_HINTS):
        return "secret"
    if any(h in haystack for h in ("dependency", "sca", "package", "cve", "vulnerab")):
        return "sca"
    return "sast"


def parse_sarif(data: bytes | str | dict[str, Any]) -> dict[str, Any]:
    """SARIF → findings в формате SecurityFinding + сводка. Ошибочный формат поднимает ValueError."""
    doc = data if isinstance(data, dict) else json.loads(data)
    if not isinstance(doc, dict) or "runs" not in doc:
        raise ValueError("это не SARIF: нет ключа runs")
    findings: list[dict[str, Any]] = []
    scanners: set[str] = set()
    last_scan: datetime | None = None
    for run in doc.get("runs") or []:
        driver = ((run.get("tool") or {}).get("driver") or {})
        tool_name = driver.get("name") or "unknown"
        scanners.add(tool_name)
        rules = {r.get("id"): r for r in (driver.get("rules") or []) if r.get("id")}
        for inv in run.get("invocations") or []:
            ts = inv.get("endTimeUtc") or inv.get("startTimeUtc")
            if ts:
                try:
                    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                    last_scan = max(last_scan, dt) if last_scan else dt
                except ValueError:
                    pass
        for res in run.get("results") or []:
            rule_id = res.get("ruleId") or ""
            rule = rules.get(rule_id, {})
            level = res.get("level") or rule.get("defaultConfiguration", {}).get("level") or "warning"
            tags = [str(t) for t in ((rule.get("properties") or {}).get("tags") or [])]
            loc = ""
            for location in res.get("locations") or []:
                phys = (location.get("physicalLocation") or {})
                uri = (phys.get("artifactLocation") or {}).get("uri")
                if uri:
                    line = (phys.get("region") or {}).get("startLine")
                    loc = f"{uri}:{line}" if line else uri
                    break
            state = (res.get("properties") or {}).get("state") or res.get("baselineState") or "open"
            status = "resolved" if str(state).lower() in ("fixed", "resolved", "absent") else "open"
            suppressed = bool(res.get("suppressions"))
            findings.append({
                "severity": _severity_from_rule(rule, str(level)),
                "kind": _kind(tool_name, rule_id, tags),
                "status": "resolved" if suppressed else status,
                "title": (res.get("message") or {}).get("text", "")[:300] or rule_id,
                "location": loc,
                "detected_at": None,
                "resolved_at": None,
            })
    return {
        "source": "sarif", "scanners": sorted(scanners), "findings": findings,
        "last_scan_at": (last_scan or datetime.now(UTC)).isoformat(),
        "counts": _counts(findings),
    }


def parse_sbom(data: bytes | str | dict[str, Any]) -> dict[str, Any]:
    """SPDX SBOM → сводка по зависимостям. Уязвимостей SPDX не содержит, поэтому findings пустой."""
    doc = data if isinstance(data, dict) else json.loads(data)
    if not isinstance(doc, dict) or not (doc.get("spdxVersion") or doc.get("packages")):
        raise ValueError("это не SPDX SBOM")
    packages = doc.get("packages") or []
    licenses: dict[str, int] = {}
    for p in packages:
        lic = p.get("licenseConcluded") or p.get("licenseDeclared") or "NOASSERTION"
        licenses[lic] = licenses.get(lic, 0) + 1
    return {
        "source": "sbom", "findings": [], "packages": len(packages),
        "licenses": dict(sorted(licenses.items(), key=lambda kv: -kv[1])[:20]),
        "name": doc.get("name", ""), "spdx_version": doc.get("spdxVersion", ""),
        "last_scan_at": doc.get("creationInfo", {}).get("created"),
        "counts": {},
    }


def _counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in findings:
        if f["status"] == "open":
            out[f["severity"]] = out.get(f["severity"], 0) + 1
    return out


def parse_upload(filename: str, data: bytes) -> tuple[str, dict[str, Any]]:
    """Определяет тип выгрузки по содержимому: сначала SARIF, затем SPDX."""
    try:
        return "sarif", parse_sarif(data)
    except (ValueError, json.JSONDecodeError):
        pass
    try:
        return "sbom", parse_sbom(data)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"не удалось распознать файл {filename}: ожидается SARIF или SPDX SBOM в формате JSON") from exc
