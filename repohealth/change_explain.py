"""Explain changes between two actual analyses of one repository and one access scope."""
from __future__ import annotations

from typing import Any

from repohealth.db import models as m
from repohealth.format import fmt_value


def explain_change(
    before: m.Score, before_snapshot: m.Snapshot, before_recommendations: list[m.Recommendation],
    after: m.Score, after_snapshot: m.Snapshot, after_recommendations: list[m.Recommendation],
) -> dict[str, Any] | None:
    """Compare analyses at one method version; label time-only changes explicitly."""
    if (before.methodology_version != after.methodology_version or before_snapshot is after_snapshot
            or (before_snapshot.id is not None and before_snapshot.id == after_snapshot.id)):
        return None
    evidence_changed = before_snapshot.content_hash != after_snapshot.content_hash
    if not evidence_changed and before.total == after.total and before.categories == after.categories:
        return None

    old_categories = before.categories or {}
    new_categories = after.categories or {}
    old_available = {key for key, value in old_categories.items() if value.get("status") == "ok"}
    new_available = {key for key, value in new_categories.items() if value.get("status") == "ok"}
    comparable = old_available == new_available and before.total is not None and after.total is not None
    comparable = comparable and ((before.explanation or {}).get("assessment", {}).get("basis")
                                 == (after.explanation or {}).get("assessment", {}).get("basis"))

    category_changes: list[dict[str, Any]] = []
    for key in old_categories.keys() | new_categories.keys():
        old, new = old_categories.get(key) or {}, new_categories.get(key) or {}
        old_score = old.get("score") if old.get("status") == "ok" else None
        new_score = new.get("score") if new.get("status") == "ok" else None
        if old_score is None and new_score is None:
            continue
        if old_score is not None and new_score is not None and abs(new_score - old_score) < 0.05:
            continue
        category_changes.append({
            "id": key, "before": old_score, "after": new_score,
            "delta": round(new_score - old_score, 1) if old_score is not None and new_score is not None else None,
            "kind": "new_data" if old_score is None else "lost_data" if new_score is None else "changed",
        })
    category_changes.sort(key=lambda item: (item["kind"] != "changed", -abs(item["delta"] or 0), item["id"]))

    def metrics(score: m.Score) -> dict[str, dict[str, Any]]:
        return {metric["id"]: {**metric, "category": cid}
                for cid, cat in ((score.explanation or {}).get("categories") or {}).items()
                for metric in cat.get("metrics", []) if metric.get("id")}

    old_metrics, new_metrics = metrics(before), metrics(after)
    metric_changes = []
    for key in old_metrics.keys() & new_metrics.keys():
        old, new = old_metrics[key], new_metrics[key]
        if old.get("raw") == new.get("raw") or old.get("norm") is None or new.get("norm") is None:
            continue
        norm_delta = abs(float(new["norm"]) - float(old["norm"]))
        metric_changes.append({
            "id": key, "category": new["category"], "title": new.get("title") or key,
            "before": fmt_value(old.get("raw"), old.get("unit", ""), old.get("display", "plain")),
            "after": fmt_value(new.get("raw"), new.get("unit", ""), new.get("display", "plain")),
            "weight": norm_delta,
        })
    metric_changes.sort(key=lambda item: (-item["weight"], item["title"]))
    for item in metric_changes:
        del item["weight"]

    old_rules = {rec.rule_id: rec for rec in before_recommendations}
    new_rules = {rec.rule_id: rec for rec in after_recommendations}
    recommendation_changes = []
    for key in old_rules.keys() | new_rules.keys():
        old, new = old_rules.get(key), new_rules.get(key)
        if old and new:
            status = "still_open"
        elif new:
            status = "new"
        else:
            status = "no_longer_triggered" if old.category in new_available else "unverifiable"
        recommendation_changes.append({
            "rule_id": key, "title": (new or old).title, "status": status,
        })
    recommendation_changes.sort(key=lambda item: ({"no_longer_triggered": 0, "unverifiable": 1, "new": 2, "still_open": 3}[item["status"]], item["title"]))

    return {
        "cause": "evidence" if evidence_changed else "time",
        "from": before_snapshot.collected_at, "to": after_snapshot.collected_at,
        "before": before.total, "after": after.total,
        "delta": round(after.total - before.total, 1) if comparable else None,
        "comparable": comparable,
        "coverage_before": round(before.confidence * 100), "coverage_after": round(after.confidence * 100),
        "category_changes": category_changes[:6], "metric_changes": metric_changes[:5],
        "recommendation_changes": recommendation_changes,
    }
