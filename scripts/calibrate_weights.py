"""Reproduce category-weight calibration from current Repo Health database.

This is a sensitivity study, not an automatic weight optimizer. SourceCraft has
no official ground-truth health label. The scored set is selected by the
screening queue, and source availability reflects API permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean, pstdev

from sqlalchemy import select

from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.methodology.engine import load_methodology

CATEGORIES = ["security", "code_health", "activity", "docs", "ci", "issues"]
PRIOR = {"security": 20, "code_health": 20, "activity": 15, "docs": 15, "ci": 15, "issues": 15}
METHOD = load_methodology()
FINAL = {cid: METHOD["categories"][cid]["weight"] for cid in CATEGORIES}


@dataclass
class Row:
    repo: str
    scores: dict[str, float | None]


def load_rows() -> list[Row]:
    rows: list[Row] = []
    with session_scope() as session:
        stmt = (select(m.Repository, m.Score)
                .join(m.Score, m.Score.id == m.Repository.current_score_id)
                .where(m.Repository.is_active.is_(True), m.Repository.visibility == "public",
                       m.Score.methodology_version == METHOD["version"]))
        for repo, score in session.execute(stmt):
            categories = score.categories or {}
            rows.append(Row(
                repo=f"{repo.org_slug}/{repo.slug}",
                scores={
                    cid: ((categories.get(cid) or {}).get("score") if (categories.get(cid) or {}).get("status") == "ok" else None)
                    for cid in CATEGORIES
                },
            ))
    return rows


def weighted_total(row: Row, weights: dict[str, int]) -> float | None:
    available = [cid for cid in CATEGORIES if row.scores[cid] is not None]
    if not available:
        return None
    weight_sum = sum(weights[cid] for cid in available)
    return sum(weights[cid] * (row.scores[cid] or 0.0) for cid in available) / weight_sum


def main() -> None:
    rows = load_rows()
    print(f"methodology_version: {METHOD['version']}")
    print(f"scored_repositories: {len(rows)}")
    if not rows:
        print("No current public scores; weight sensitivity cannot be estimated.")
        return
    signals: dict[str, float] = {}
    for cid in CATEGORIES:
        values = [r.scores[cid] for r in rows if r.scores[cid] is not None]
        availability = len(values) / len(rows) if rows else 0.0
        variance = pstdev(values) / 100 if len(values) > 1 else 0.0
        # Tier recency overlaps Activity, while ratings and reactions measure
        # popularity. None of these is an independent health label.
        signals[cid] = 0.60 * PRIOR[cid] / 100 + 0.25 * availability + 0.15 * variance
        print(
            f"{cid:12} availability={availability:.3f} variance={variance:.3f} "
            f"signal={signals[cid]:.3f}"
        )
    signal_sum = sum(signals.values())
    data_weights = {cid: 100 * signals[cid] / signal_sum for cid in CATEGORIES}
    blended = {cid: 0.65 * PRIOR[cid] + 0.35 * data_weights[cid] for cid in CATEGORIES}
    print("data_weights:", {cid: round(data_weights[cid], 1) for cid in CATEGORIES})
    print("blended:", {cid: round(blended[cid], 1) for cid in CATEGORIES})
    print("final:", FINAL)

    deltas = []
    for row in rows:
        old = weighted_total(row, PRIOR)
        new = weighted_total(row, FINAL)
        if old is not None and new is not None:
            deltas.append(new - old)
    print(
        "score_delta:",
        {
            "mean": round(mean(deltas), 2),
            "std": round(pstdev(deltas), 2),
            "min": round(min(deltas), 2),
            "max": round(max(deltas), 2),
            "abs_gt_3": sum(abs(x) > 3 for x in deltas),
            "abs_gt_5": sum(abs(x) > 5 for x in deltas),
        },
    )


if __name__ == "__main__":
    main()
