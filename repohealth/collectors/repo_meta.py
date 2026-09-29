from __future__ import annotations

from typing import Any

from repohealth.collectors.base import parse_dt
from repohealth.snapshot.models import RepoMeta

REACTION_NAMES = {"positive_low": "like", "positive_medium": "heart", "positive_high": "diamond"}


def parse_repo(raw: dict[str, Any]) -> RepoMeta:
    """Объект репозитория API → RepoMeta. Счётчики служат подсказками, не доказательством отсутствия сущности."""
    rating = raw.get("rating") or {}
    reactions = {REACTION_NAMES.get(r.get("type"), r.get("type")): int(r.get("count") or 0) for r in rating.get("reaction_counts") or []}
    counters = {k: int(v or 0) for k, v in (raw.get("counters") or {}).items()}
    return RepoMeta(
        id=raw["id"],
        org=raw["organization"]["slug"],
        slug=raw["slug"],
        web_url=raw.get("web_url") or f"https://sourcecraft.dev/{raw['organization']['slug']}/{raw['slug']}",
        default_branch=raw.get("default_branch") or "main",
        description=(raw.get("description") or "").strip(),
        language=(raw.get("language") or {}).get("name") or None,
        visibility=raw.get("visibility") or "public",
        is_empty=bool(raw.get("is_empty")),
        is_template=(raw.get("template_type") or "not_a_template") != "not_a_template",
        is_fork=bool(raw.get("parent")),
        last_updated=parse_dt(raw.get("last_updated")),
        counters=counters,
        rating_value=float(rating.get("value") or 0.0),
        rating_percentile=int(rating["percentile"]) if rating.get("percentile") is not None else None,
        reactions=reactions,
        external_links=[link.get("link") for link in raw.get("links") or [] if link.get("link")],
    )


def likes_total(meta: RepoMeta) -> int:
    return sum(meta.reactions.values())


def has_signals(meta: RepoMeta, recent_days: int = 90) -> bool:
    """Есть ли у репозитория хоть один признак жизни: иначе он идёт по облегчённому пути."""
    from datetime import UTC, datetime, timedelta

    if meta.is_empty:
        return False
    if any(meta.counters.get(k, 0) > 0 for k in ("pull_requests", "issues", "tags", "forks")):
        return True
    if likes_total(meta) > 0 or meta.rating_value > 0:
        return True
    if meta.last_updated and meta.last_updated > datetime.now(UTC) - timedelta(days=recent_days):
        return True
    return False
