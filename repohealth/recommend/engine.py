"""Движок рекомендаций: правила из rules.yaml, честный ожидаемый эффект через пересчёт методики (what-if)."""
from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from repohealth.methodology.engine import ScoreResult
    from repohealth.snapshot.models import Snapshot

RULES_PATH = Path(__file__).with_name("rules.yaml")


@lru_cache
def load_rules(path: str | None = None) -> dict[str, Any]:
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


class _Fmt(dict):
    """Форматтеры для шаблонов текста: {raw[x]}, {pct[x]}, {fmt[x]}, {days[x]}."""

    def __missing__(self, key: str) -> str:
        return "?"


def _render(template: str, raw: dict[str, Any]) -> str:
    pct = _Fmt({k: f"{v * 100:.0f}%" for k, v in raw.items() if isinstance(v, int | float) and not isinstance(v, bool)})
    fmt = _Fmt({k: (f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)) for k, v in raw.items()})
    days = _Fmt({k: f"{int(v)}" for k, v in raw.items() if isinstance(v, int | float) and not isinstance(v, bool)})
    rawf = _Fmt({k: (f"{v:.1f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)) for k, v in raw.items()})
    try:
        return template.format(raw=rawf, pct=pct, fmt=fmt, days=days)
    except (KeyError, IndexError, ValueError):
        return template


def recommend(snap: Snapshot, result: ScoreResult, methodology: dict[str, Any] | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    from repohealth.methodology.engine import _eval, comparable_score_delta, score_snapshot

    rules = load_rules()
    sev_w, eff_w = rules["severity_weight"], rules["effort_weight"]
    raw = dict(result.raw)
    raw["code.todo_total_int"] = snap.code.todo_total if snap.code else 0
    norm = {m.id: m.norm for c in result.categories.values() for m in c.metrics}
    cat = {k: v.score for k, v in result.categories.items()}
    out: list[dict[str, Any]] = []
    fact_urls = {f.key: f.url for f in snap.facts}
    evidence_method = bool(methodology and methodology.get("aggregation") == "evidence_bounds")
    for rule in rules["rules"]:
        if methodology and methodology.get("aggregation") == "evidence_bounds" and rule.get("diagnostic_only_v2"):
            continue
        if not (methodology and methodology.get("aggregation") == "evidence_bounds") and rule.get("since_version") == "2.0":
            continue
        if result.categories.get(rule["category"], None) is None or (
            result.categories[rule["category"]].status != "ok" and not rule.get("allow_no_data")
            and not (methodology and methodology.get("aggregation") == "evidence_bounds")
        ):
            # Исключение возможно только для факта об отсутствии актуального скана.
            continue
        condition = rule.get("when_v2", rule["when"]) if evidence_method else rule["when"]
        if not _eval(condition, raw, norm, cat):
            continue
        delta = None
        data_note = rule.get("delta_note", "")
        if rule.get("whatif") or rule.get("whatif_security"):
            overrides = overrides_for_rules([rule["id"]], snap=snap, raw=raw, now=now)
            if overrides:
                what = score_snapshot(snap, overrides=overrides, methodology=methodology, now=now, with_recommendations=False)
                delta = comparable_score_delta(result, what)
                if security_clean_scan_unverified(snap, overrides):
                    delta = None
                    data_note = "Эффект станет понятен после подтверждённого сканирования текущего коммита."
                elif delta is None and result.total is not None and what.total is not None:
                    data_note = "Эффект пока нельзя оценить: после изменения нужны новые данные для сопоставимого расчёта."
        active_gates = {g["id"]: g for c in result.categories.values() for g in c.gates if g.get("applied")}
        resolves = rule.get("resolves_gate")
        category_gates = {g["id"] for g in result.categories[rule["category"]].gates if g.get("applied")}
        blocking = [active_gates[gid]["title"] for gid in category_gates if gid != resolves]
        note = data_note
        if delta is not None and delta <= 0.05 and blocking:
            note = ("Эффект проявится только вместе с устранением другого ограничения категории: "
                    + "; ".join(blocking) + ".")
        severity = rule["severity"]
        for condition in rule.get("severity_when", []):
            if _eval(condition["when"], raw, norm, cat):
                severity = condition["severity"]
                break
        priority = sev_w[severity] * max(delta or 0.0, 0.5) / eff_w[rule["effort"]] + (100 if resolves in active_gates else 0)
        link = rule.get("link") or ""
        branch = snap.meta.default_branch or "main"
        url = snap.meta.web_url + link.replace("{branch}", branch) if link else snap.meta.web_url
        evidence_keys = rule.get("evidence_v2", rule.get("evidence", [])) if evidence_method else rule.get("evidence", [])
        evidence = [{"key": k, "url": fact_urls.get(k, url)} for k in evidence_keys]
        if link and url not in {e["url"] for e in evidence}:
            evidence.append({"key": "страница в SourceCraft", "url": url})
        out.append({
            "rule_id": rule["id"], "category": rule["category"], "severity": severity, "effort": rule["effort"],
            "title": _render(rule["title"], raw), "problem": _render(rule["problem"], raw), "why": rule["why"], "action": _render(rule["action"], raw),
            "evidence": evidence, "expected_delta": delta, "delta_note": note, "priority": round(priority, 2),
        })
    out.sort(key=lambda r: -r["priority"])
    return out


def _security_overrides(rule_ids: list[str], snap: Snapshot, raw: dict[str, Any], now: datetime | None) -> dict[str, Any]:
    """Меняем связанные AppSec-счётчики вместе, чтобы what-if не завышал эффект."""
    from repohealth.methodology.metrics import SEVERITY_WEIGHT, _days

    if not snap.security or "security.open_weighted" not in raw:
        return {}
    ids = set(rule_ids)
    if not ids.intersection({"sec.critical_open", "sec.appsec_open", "sec.secret_open", "sec.secret_high"}):
        return {}
    open_findings = [finding for finding in snap.security.findings if finding.status == "open"]
    def selected(finding: Any) -> bool:
        return (
            ("sec.critical_open" in ids and finding.severity == "critical")
            or ("sec.appsec_open" in ids and finding.kind != "secret" and finding.severity != "critical")
            or ("sec.secret_open" in ids and finding.kind == "secret")
            or ("sec.secret_high" in ids and finding.kind == "secret" and finding.severity in {"high", "critical"})
        )
    remaining = [finding for finding in open_findings if not selected(finding)]
    fixed_count = len(open_findings) - len(remaining)
    if not fixed_count:
        return {}
    overrides: dict[str, Any] = {
        "security.open_weighted": sum(SEVERITY_WEIGHT.get(f.severity, 1.0) for f in remaining),
        "security.open_critical": sum(f.severity == "critical" for f in remaining),
        "security.open_secrets": sum(f.kind == "secret" for f in remaining),
        "security.open_secrets_high": sum(f.kind == "secret" and f.severity in {"high", "critical"} for f in remaining),
        "security.open_noncritical_nonsecret": sum(f.kind != "secret" and f.severity != "critical" for f in remaining),
        "security.open_high_nonsecret": sum(f.kind != "secret" and f.severity == "high" for f in remaining),
    }
    if raw.get("security.resolved_ratio_90d") is not None:
        current_time = now or datetime.now(UTC)
        resolved = sum(
            f.status == "resolved" and f.resolved_at is not None
            and (age := _days(current_time, f.resolved_at)) is not None and age <= 90
            for f in snap.security.findings
        )
        overrides["security.resolved_ratio_90d"] = (resolved + fixed_count) / (resolved + len(open_findings))
    return overrides


def security_clean_scan_unverified(snap: Snapshot, overrides: dict[str, Any]) -> bool:
    """Отсутствие оставшихся находок API не доказывает успешный чистый скан."""
    return bool(
        snap.security and snap.security.source == "sourcecraft_appsec"
        and snap.security.last_scan_at is None
        and "security.open_weighted" in overrides
        and overrides["security.open_weighted"] == 0
        and any(f.status == "open" for f in snap.security.findings)
    )


def overrides_for_rules(rule_ids: list[str], snap: Snapshot | None = None, raw: dict[str, Any] | None = None,
                        now: datetime | None = None) -> dict[str, Any]:
    """Слитые what-if подмены для набора правил: «что будет, если выполнить эти рекомендации»."""
    rules = {r["id"]: r for r in load_rules()["rules"]}
    merged: dict[str, Any] = {}
    for rid in rule_ids:
        rule = rules.get(rid)
        if rule and rule.get("whatif"):
            merged.update(rule["whatif"])
    if snap is not None:
        if raw is None:
            from repohealth.methodology.metrics import compute_raw
            raw = compute_raw(snap, now=snap.collected_at)[0]
        merged.update(_security_overrides(rule_ids, snap, raw, now))
    return merged


def known_rule_ids() -> set[str]:
    return {r["id"] for r in load_rules()["rules"]}
