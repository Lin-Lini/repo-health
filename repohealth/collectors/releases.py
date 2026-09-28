from __future__ import annotations

from repohealth.collectors.base import CollectorResult, Context, fact, parse_dt
from repohealth.snapshot.models import ReleaseRec, ReleasesStats, SourceStatus


def collect_releases(ctx: Context) -> CollectorResult:
    stats = ReleasesStats()
    for raw in ctx.client.releases(ctx.org, ctx.slug, limit=100):
        stats.items.append(ReleaseRec(
            tag=raw.get("tag") or "", status=raw.get("status") or "",
            released_at=parse_dt(raw.get("released_at")) or parse_dt(raw.get("created_at")),
            is_pre_release=bool(raw.get("is_pre_release")),
        ))
    latest = None
    for raw in ctx.client.tags(ctx.org, ctx.slug, limit=300):
        stats.tags_total += 1
        d = parse_dt(((raw.get("commit") or {}).get("committer") or {}).get("date")) or parse_dt((raw.get("author") or {}).get("date"))
        if d and (latest is None or d > latest):
            latest = d
    stats.latest_tag_at = latest
    facts = [fact("releases.count", len(stats.items), "releases", ctx.url("/releases")), fact("tags.count", stats.tags_total, "releases", ctx.url("/tags"))]
    if not stats.items and not stats.tags_total:
        return CollectorResult("releases", SourceStatus.NOT_APPLICABLE, stats, note="нет релизов и тегов", facts=facts)
    return CollectorResult("releases", SourceStatus.OK, stats, facts=facts)
