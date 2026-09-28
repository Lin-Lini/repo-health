"""Security только из данных AppSec SourceCraft.

Доступные каналы: комментарии Security Bot в pull request (`type=appsec`) и выгрузки SARIF/SBOM,
загруженные владельцем репозитория. Собственное сканирование не выполняется (ограничение ТЗ).
"""
from __future__ import annotations

from datetime import datetime

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import PullsStats, SecurityFinding, SecurityStats, SourceStatus

NO_DATA_NOTE = ("данные AppSec недоступны через API: включите сканирование безопасности в репозитории "
                "или загрузите выгрузку SARIF/SBOM")


def _parse_dt(value: object) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _from_uploads(stats: SecurityStats, uploads: list[dict]) -> str | None:
    """Заполняет stats из последней выгрузки. Возвращает пояснение, если findings не получены."""
    if not uploads:
        return None
    latest = max(uploads, key=lambda u: str(u.get("uploaded_at") or ""))
    stats.source = latest.get("source") or latest.get("kind") or "upload"
    stats.scanning_enabled = True
    stats.last_scan_at = _parse_dt(latest.get("last_scan_at")) or _parse_dt(latest.get("uploaded_at"))
    for raw in latest.get("findings") or []:
        fields = {k: v for k, v in raw.items() if k in SecurityFinding.model_fields}
        fields["detected_at"] = _parse_dt(fields.get("detected_at"))
        fields["resolved_at"] = _parse_dt(fields.get("resolved_at"))
        stats.findings.append(SecurityFinding(**fields))
    if not stats.findings and latest.get("packages"):
        return f"загружен SBOM ({latest['packages']} пакетов); сведений об уязвимостях в SPDX нет"
    return None


def _from_pr_comments(stats: SecurityStats, pulls: PullsStats) -> None:
    """Комментарии SourceCraft Security Bot: критичность в них не указана, поэтому severity = unknown."""
    stats.source = "pr_comments"
    for pull in pulls.items:
        for _ in range(pull.appsec_comments or 0):
            stats.findings.append(SecurityFinding(
                kind="unknown", severity="unknown",
                status="open" if pull.status in ("open", "draft") else "resolved",
                title="Замечание SourceCraft Security Bot в pull request",
                location=f"PR {pull.slug}",
            ))


def collect_security(ctx: Context) -> CollectorResult:
    pulls: PullsStats | None = ctx.extra.get("pulls_stats")
    uploads: list[dict] = ctx.extra.get("security_uploads") or []
    stats = SecurityStats()
    note: str | None = None
    if uploads:
        note = _from_uploads(stats, uploads)
    elif pulls and any((p.appsec_comments or 0) > 0 for p in pulls.items):
        _from_pr_comments(stats, pulls)
    if not stats.findings:
        if stats.scanning_enabled and stats.source != "sbom":
            facts = [
                fact("security.open_by_severity", {}, "security", ctx.url("/security")),
                fact("security.source", stats.source, "security", ctx.url("/security")),
            ]
            return CollectorResult("security", SourceStatus.OK, stats, facts=facts, note=note or f"источник: {stats.source}, открытых findings нет")
        return CollectorResult("security", SourceStatus.NOT_APPLICABLE, stats, note=note or NO_DATA_NOTE)
    for finding in stats.findings:
        if finding.status == "resolved":
            stats.resolved_90d += 1
        elif finding.status == "open":
            stats.open_by_severity[finding.severity] = stats.open_by_severity.get(finding.severity, 0) + 1
            if finding.kind == "secret":
                stats.open_secrets += 1
    facts = [
        fact("security.open_by_severity", stats.open_by_severity, "security", ctx.url("/security")),
        fact("security.source", stats.source, "security", ctx.url("/security")),
    ]
    return CollectorResult("security", SourceStatus.OK, stats, facts=facts, note=f"источник: {stats.source}")
