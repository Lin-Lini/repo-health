"""Движок рекомендаций: правила из rules.yaml, честный ожидаемый эффект через пересчёт методики (what-if)."""
from __future__ import annotations

from datetime import datetime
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
    for rule in rules["rules"]:
        if result.categories.get(rule["category"], None) is None or result.categories[rule["category"]].status != "ok":
            # рекомендации по категориям без данных не выдаём: там нечего подтверждать фактами
            continue
        if not _eval(rule["when"], raw, norm, cat):
            continue
        delta = None
        data_note = ""
        if rule.get("whatif"):
            what = score_snapshot(snap, overrides=rule["whatif"], methodology=methodology, now=now, with_recommendations=False)
            delta = comparable_score_delta(result, what)
            if delta is None and result.total is not None and what.total is not None:
                data_note = "Эффект пока нельзя оценить: после изменения нужны новые данные для сопоставимого расчёта."
        active_gates = {g["id"]: g for c in result.categories.values() for g in c.gates if g.get("applied")}
        resolves = rule.get("resolves_gate")
        category_gates = {g["id"] for g in result.categories[rule["category"]].gates if g.get("applied")}
        blocking = [active_gates[gid]["title"] for gid in category_gates if gid != resolves]
        note = data_note
        if delta is not None and delta <= 0.05 and blocking:
            note = ("Эффект проявится только вместе с устранением другого ограничения категории: "
                    + "; ".join(blocking) + ".")
        priority = sev_w[rule["severity"]] * max(delta or 0.0, 0.5) / eff_w[rule["effort"]] + (100 if resolves in active_gates else 0)
        link = rule.get("link") or ""
        branch = snap.meta.default_branch or "main"
        url = snap.meta.web_url + link.replace("{branch}", branch) if link else snap.meta.web_url
        evidence = [{"key": k, "url": fact_urls.get(k, url)} for k in rule.get("evidence", [])]
        if link and url not in {e["url"] for e in evidence}:
            evidence.append({"key": "страница в SourceCraft", "url": url})
        out.append({
            "rule_id": rule["id"], "category": rule["category"], "severity": rule["severity"], "effort": rule["effort"],
            "title": _render(rule["title"], raw), "problem": _render(rule["problem"], raw), "why": rule["why"], "action": _render(rule["action"], raw),
            "evidence": evidence, "expected_delta": delta, "delta_note": note, "priority": round(priority, 2),
        })
    out.sort(key=lambda r: -r["priority"])
    return out


def overrides_for_rules(rule_ids: list[str]) -> dict[str, Any]:
    """Слитые what-if подмены для набора правил: «что будет, если выполнить эти рекомендации»."""
    rules = {r["id"]: r for r in load_rules()["rules"]}
    merged: dict[str, Any] = {}
    for rid in rule_ids:
        rule = rules.get(rid)
        if rule and rule.get("whatif"):
            merged.update(rule["whatif"])
    return merged


def known_rule_ids() -> set[str]:
    return {r["id"] for r in load_rules()["rules"]}
