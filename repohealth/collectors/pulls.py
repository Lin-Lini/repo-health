from __future__ import annotations

from repohealth.collectors.base import CollectorResult, Context, fact, parse_dt
from repohealth.snapshot.models import PullRec, PullsStats, SourceStatus
from repohealth.sourcecraft.client import ApiError


def collect_pulls(ctx: Context) -> CollectorResult:
    s = ctx.settings
    raw_items = list(ctx.client.pulls(ctx.org, ctx.slug, limit=s.cap_pulls))
    if not raw_items:
        return CollectorResult("pulls", SourceStatus.NOT_APPLICABLE, PullsStats(), note="в репозитории нет pull requests")
    truncated = len(raw_items) >= s.cap_pulls
    items: list[PullRec] = []
    for raw in raw_items:
        items.append(PullRec(
            slug=str(raw.get("slug")),
            status=raw.get("status") or "unknown",
            author=(raw.get("author") or {}).get("slug") or "",
            created_at=parse_dt(raw.get("created_at")) or parse_dt(raw.get("updated_at")),
            updated_at=parse_dt(raw.get("updated_at")),
            merged_by=((raw.get("merge_info") or {}).get("merger") or {}).get("slug") or "",
        ))
    # Детали (ревьюеры, комментарии, merge-checks) — для последних N по дате, в первую очередь open/merged.
    detailed = 0
    ordered = sorted(items, key=lambda r: (r.status not in ("open", "merged", "merging"), -(r.created_at.timestamp())))
    for rec in ordered[: s.cap_pull_detail]:
        try:
            reviewers = ctx.client.pull_reviewers(ctx.org, ctx.slug, rec.slug)
            rec.reviewers = len(reviewers)
            rec.approvals = sum(1 for r in reviewers if (r.get("review_decision") or "") == "approve")
            comments = list(ctx.client.pull_comments(ctx.org, ctx.slug, rec.slug, limit=200))
            rec.comments = len(comments)
            rec.appsec_comments = sum(1 for c in comments if (c.get("type") or "default") == "appsec")
            checks = ctx.client.merge_checks(ctx.org, ctx.slug, rec.slug)
            rec.merge_check_status = checks.get("status")
            rec.has_conflicts = (checks.get("conflicts") or {}).get("status") == "failure"
            rec.ci_workflows = [
                {"workflow": w.get("workflow_slug"), "status": w.get("status"), "disabled": bool(w.get("disabled")),
                 "run_slug": w.get("run_slug") or "", "created_at": w.get("created_at")}
                for w in checks.get("ci_workflows") or []
            ]
            detailed += 1
        except ApiError:
            continue
    by_status: dict[str, int] = {}
    for r in items:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    stats = PullsStats(total_seen=len(items), by_status=by_status, items=items, detailed=detailed)
    facts = [fact("pulls.total_seen", len(items), "pulls", ctx.url("/pulls")), fact("pulls.by_status", by_status, "pulls", ctx.url("/pulls"))]
    return CollectorResult("pulls", SourceStatus.PARTIAL if truncated else SourceStatus.OK, stats,
                           completeness=0.9 if truncated else 1.0, facts=facts)
