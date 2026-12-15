from __future__ import annotations

import re
from datetime import UTC, datetime

from repohealth.collectors.base import CollectorResult, Context, fact, parse_dt
from repohealth.snapshot.models import IssueRec, IssuesStats, SourceStatus
from repohealth.sourcecraft.client import ApiError

STATUS_MAP = {"initial": "initial", "in_progress": "in_progress", "completed": "completed", "cancelled": "cancelled"}


def collect_issues(ctx: Context) -> CollectorResult:
    s = ctx.settings
    items: list[IssueRec] = []
    raw_items = list(ctx.client.issues(ctx.org, ctx.slug, limit=s.cap_issues))
    if not raw_items:
        return CollectorResult("issues", SourceStatus.NOT_APPLICABLE, IssuesStats(), note="в репозитории нет issues")
    truncated = len(raw_items) >= s.cap_issues
    for raw in raw_items:
        st = raw.get("status") or {}
        stype = STATUS_MAP.get(st.get("status_type"), "unknown")
        updated_at = parse_dt(raw.get("updated_at"))
        closed_at = None
        if stype in ("completed", "cancelled"):
            closed_at = parse_dt(raw.get("completed_at")) or updated_at
        rec = IssueRec(
            slug=str(raw.get("slug")),
            status_type=stype,
            status_slug=st.get("slug") or "",
            priority=raw.get("priority") or "",
            author=(raw.get("author") or {}).get("slug") or "",
            assignee=(raw.get("assignee") or {}).get("slug") or "",
            labels=len(raw.get("labels") or []),
            created_at=parse_dt(raw.get("created_at")) or updated_at,
            updated_at=updated_at,
            closed_at=closed_at,
        )
        items.append(rec)
    # Collect the measured response cohort before spending the budget on young
    # or cancelled issues. Missing comments never mean an absent response.
    now = datetime.now(UTC)
    def response_cohort(rec: IssueRec) -> bool:
        age = (now - rec.created_at).total_seconds() / 86400
        return rec.status_type != "cancelled" and 7 <= age <= 180
    ordered = sorted(items, key=lambda r: (not response_cohort(r), -r.created_at.timestamp()))
    sampled = 0
    for rec in ordered[: s.cap_issue_comments_issues]:
        try:
            comments = list(ctx.client.issue_comments(ctx.org, ctx.slug, rec.slug, limit=100))
        except ApiError:
            continue
        sampled += 1
        rec.comments = len(comments)
        rec.comments_complete = len(comments) < 100
        rec.response_checked = bool(rec.author) and all(
            (c.get("author") or {}).get("slug") and (created := parse_dt(c.get("created_at")))
            and rec.created_at <= created <= now for c in comments
        )
        for c in sorted(comments, key=lambda c: c.get("created_at") or ""):
            identity = c.get("author") or {}
            author = identity.get("slug") or ""
            created = parse_dt(c.get("created_at"))
            bot = identity.get("is_bot") or identity.get("type") in {"bot", "service_account"} or re.search(r"(?:^|[-_\[])bot(?:$|[-_\]])|\[bot\]$|^(?:assistant|appsec|code-review-agent)$", author, re.I)
            if not author or not created:
                rec.response_checked = False
            if author and author != rec.author and not bot and created and rec.created_at <= created <= now:
                rec.first_response_hours = round((created - rec.created_at).total_seconds() / 3600, 2)
                break
    stats = IssuesStats(
        total_seen=len(items),
        open=sum(1 for r in items if r.status_type in ("initial", "in_progress")),
        closed=sum(1 for r in items if r.status_type == "completed"),
        cancelled=sum(1 for r in items if r.status_type == "cancelled"),
        items=items,
        comments_sampled=sampled,
    )
    facts = [
        fact("issues.open", stats.open, "issues", ctx.url("/issues")),
        fact("issues.closed", stats.closed, "issues", ctx.url("/issues")),
    ]
    status = SourceStatus.PARTIAL if truncated else SourceStatus.OK
    return CollectorResult("issues", status, stats, completeness=0.9 if truncated else 1.0,
                           note=f"учтены последние {s.cap_issues}" if truncated else "", facts=facts)
