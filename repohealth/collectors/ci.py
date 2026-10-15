from __future__ import annotations

from repohealth.collectors.base import CollectorResult, Context, fact, parse_dt
from repohealth.snapshot.models import CIStats, RunRec, SourceStatus
from repohealth.sourcecraft.client import AccessDenied


def collect_ci(ctx: Context) -> CollectorResult:
    """CI-запуски доступны только при праве listCIFlux (свои репо). Для остальных — статус access_restricted,
    конфигурация проверяется отдельно; merge-checks не заменяют историю прогонов."""
    stats = CIStats()
    ci_cfg = ctx.extra.get("ci_config")  # заполняет files-коллектор, если он отработал раньше
    if ci_cfg is not None:
        stats.config_present = bool(ci_cfg) and not ci_cfg.get("invalid", True)
        stats.config_workflows = list((ci_cfg or {}).get("workflows") or [])
        stats.config_triggers = list((ci_cfg or {}).get("triggers") or [])
    pulls = ctx.extra.get("pulls_stats")
    if pulls:
        for pr in pulls.items:
            for w in pr.ci_workflows or []:
                stats.pr_workflow_statuses.append({"pr": pr.slug, "pr_status": pr.status, **w})
    try:
        runs = list(ctx.client.ci_runs(ctx.org, ctx.slug, limit=ctx.settings.cap_ci_runs))
    except AccessDenied:
        return CollectorResult("ci", SourceStatus.ACCESS_RESTRICTED, stats,
                               note="запуски CI видны только участникам репозитория; конфигурация проверяется отдельно")
    for raw in runs:
        dates = raw.get("dates") or {}
        stats.runs.append(RunRec(
            slug=str(raw.get("slug")),
            status=raw.get("status") or "unknown",
            event_type=raw.get("event_type") or "",
            created_at=parse_dt(dates.get("created_at")),
            started_at=parse_dt(dates.get("started_at")),
            finished_at=parse_dt(dates.get("finished_at")),
            workflows=[w.get("slug") for w in raw.get("workflows") or [] if w.get("slug")],
        ))
    if not runs and not stats.config_present and not stats.pr_workflow_statuses:
        return CollectorResult("ci", SourceStatus.NOT_APPLICABLE, stats, note="CI не настроен")
    facts = [fact("ci.runs_seen", len(stats.runs), "ci", ctx.url("/cicd/runs"))]
    return CollectorResult("ci", SourceStatus.OK, stats, facts=facts)
