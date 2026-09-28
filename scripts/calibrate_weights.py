"""Reproduce category-weight calibration from current Repo Health database.

The script intentionally keeps the optimizer conservative: SourceCraft has no
official ground-truth health label, so the final proposal blends the terms of
reference prior with observed availability, variance and weak external signals.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import mean, pstdev

from sqlalchemy import select

from repohealth.db import models as m
from repohealth.db.session import session_scope

CATEGORIES = ["security", "code_health", "activity", "docs", "ci", "issues"]
PRIOR = {"security": 20, "code_health": 20, "activity": 15, "docs": 15, "ci": 15, "issues": 15}
FINAL = {"security": 18, "code_health": 21, "activity": 18, "docs": 17, "ci": 13, "issues": 13}
TIER_SCORE = {"hot": 1.0, "warm": 0.7, "cold": 0.3, "no_signal": 0.1, "empty": 0.0}


@dataclass
class Row:
    repo: str
    tier: str
    likes: int
    rating_percentile: int | None
    scores: dict[str, float | None]

    @property
    def proxy(self) -> float:
        rating = 1 - (min(max(self.rating_percentile or 100, 1), 100) - 1) / 99 if self.rating_percentile else 0.0
        likes = min(math.log1p(self.likes) / math.log1p(100), 1.0)
        return 0.45 * TIER_SCORE.get(self.tier, 0.0) + 0.35 * rating + 0.20 * likes


def corr(xs: list[float], ys: list[float]) -> float:
    if len(xs) < 3:
        return 0.0
    mx, my = mean(xs), mean(ys)
    sx = sum((x - mx) ** 2 for x in xs)
    sy = sum((y - my) ** 2 for y in ys)
    if sx <= 0 or sy <= 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / math.sqrt(sx * sy)


def load_rows() -> list[Row]:
    rows: list[Row] = []
    with session_scope() as session:
        stmt = select(m.Repository, m.Score).join(m.Score, m.Score.id == m.Repository.current_score_id)
        for repo, score in session.execute(stmt):
            categories = score.categories or {}
            rows.append(Row(
                repo=f"{repo.org_slug}/{repo.slug}",
                tier=repo.tier,
                likes=repo.likes_total or 0,
                rating_percentile=repo.rating_percentile,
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
    print(f"scored_repositories: {len(rows)}")
    signals: dict[str, float] = {}
    for cid in CATEGORIES:
        values = [r.scores[cid] for r in rows if r.scores[cid] is not None]
        availability = len(values) / len(rows) if rows else 0.0
        variance = pstdev(values) / 100 if len(values) > 1 else 0.0
        pairs = [(r.scores[cid], r.proxy) for r in rows if r.scores[cid] is not None]
        proxy_corr = max(corr([p[0] for p in pairs], [p[1] for p in pairs]), 0.0) if pairs else 0.0
        signals[cid] = 0.50 * PRIOR[cid] / 100 + 0.25 * availability + 0.15 * variance + 0.10 * proxy_corr
        print(
            f"{cid:12} availability={availability:.3f} variance={variance:.3f} "
            f"proxy_corr={proxy_corr:.3f} signal={signals[cid]:.3f}"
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
