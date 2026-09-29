"""Security из SourceCraft AppSec или проверяемых выгрузок; PR-комментарии — лишь наблюдение."""
from __future__ import annotations

from datetime import UTC, datetime

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import PullsStats, SecurityFinding, SecurityStats, SourceStatus
from repohealth.sourcecraft.client import AccessDenied, ApiError, SourceCraftClient

NO_DATA_NOTE = ("подтверждённые результаты AppSec недоступны; отсутствие записей не означает "
                "отсутствие уязвимостей")
APPSEC_PAGE_LIMIT = 100
APPSEC_SEVERITIES = {1: "low", 2: "medium", 3: "high", 4: "critical"}
APPSEC_ENGINES = {1: "secret", 2: "sca", 3: "sast", 4: "dast"}


def _from_sourcecraft(ctx: Context, stats: SecurityStats) -> str | None:
    """Read the latest AppSec defect groups without persisting codeBlock or other raw response fields.

    A blank list does not establish that a successful scan ever happened. Unknown enums and
    truncated pagination are errors, so they cannot accidentally improve Security Score.
    """
    token = ctx.extra.get("appsec_token")
    if not token or not ctx.meta.id:
        return None
    with SourceCraftClient(token, base_url=ctx.settings.sc_appsec_base,
                           rps=ctx.settings.sc_rate_limit_rps,
                           timeout=ctx.settings.sc_timeout_s,
                           max_retries=ctx.settings.sc_max_retries,
                           redis_url=getattr(ctx.settings, "redis_url", None)) as client:
        page_token: str | None = None
        groups: list[dict] = []
        for _ in range(APPSEC_PAGE_LIMIT):
            params = {"gitRepo": ctx.meta.id, "pageSize": 100, "status": "OPEN"}
            if page_token:
                params["pageToken"] = page_token
            response = client.get("/v1/defect-groups", params)
            if not isinstance(response, dict) or not isinstance(response.get("data"), list):
                raise ValueError("неожиданный формат ответа SourceCraft AppSec")
            groups.extend(response["data"])
            page_token = response.get("nextPageToken") or None
            if not page_token:
                break
        else:
            raise ValueError("список SourceCraft AppSec превысил лимит страниц")

    if not groups:
        return "SourceCraft AppSec не вернул находок; успешный чистый скан не подтверждён"
    head_sha = ctx.meta.head_sha
    current_groups = [raw for raw in groups if raw.get("latestCommit") == head_sha] if head_sha else []
    if not current_groups:
        stats.current_head_unverified = True
        stats.prior_open_count = len(groups)
        return (f"SourceCraft AppSec хранит {len(groups)} открытых находок, но на текущем "
                "коммите их актуальность не подтверждена; Security не входит в Score")
    findings: list[SecurityFinding] = []
    for raw in current_groups:
        status = raw.get("status")
        severity = raw.get("severity")
        engine = raw.get("engineType")
        if status != 0 or severity not in APPSEC_SEVERITIES:
            raise ValueError("SourceCraft AppSec вернул неизвестный статус или критичность")
        location = str(raw.get("fileName") or "")
        if location and isinstance(raw.get("startLine"), int) and raw["startLine"] > 0:
            location += f":{raw['startLine']}"
        seen = raw.get("latestTimeFound")
        detected_at = datetime.fromtimestamp(seen / 1000, UTC) if isinstance(seen, (int, float)) and seen > 0 else None
        findings.append(SecurityFinding(
            severity=APPSEC_SEVERITIES[severity], kind=APPSEC_ENGINES.get(engine, "other"),
            status="open", title=str(raw.get("ruleName") or ""),
            location=location, detected_at=detected_at,
        ))
    stats.source = "sourcecraft_appsec"
    stats.findings = findings
    stats.scanning_enabled = True
    # latestTimeFound belongs to a finding, not to the scan. Keep scan freshness unknown.
    stale_count = len(groups) - len(current_groups)
    note = "SourceCraft AppSec: открытые находки; дата скана и число исправленных не подтверждены"
    if stale_count:
        note += f"; исторических находок вне текущего коммита: {stale_count}"
    return note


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
    stats.current_head_unverified = False
    stats.prior_open_count = 0
    stats.source = latest.get("source") or latest.get("kind") or "upload"
    stats.scanning_enabled = True
    stats.last_scan_at = _parse_dt(latest.get("last_scan_at"))
    for raw in latest.get("findings") or []:
        fields = {k: v for k, v in raw.items() if k in SecurityFinding.model_fields}
        fields["detected_at"] = _parse_dt(fields.get("detected_at"))
        fields["resolved_at"] = _parse_dt(fields.get("resolved_at"))
        stats.findings.append(SecurityFinding(**fields))
    if not stats.findings and latest.get("packages"):
        return f"загружен SBOM ({latest['packages']} пакетов); сведений об уязвимостях в SPDX нет"
    return "пользовательская выгрузка SARIF; её происхождение сервис не может проверить"


def collect_security(ctx: Context) -> CollectorResult:
    pulls: PullsStats | None = ctx.extra.get("pulls_stats")
    uploads: list[dict] = ctx.extra.get("security_uploads") or []
    stats = SecurityStats()
    note: str | None = None
    appsec_error: str | None = None
    if ctx.extra.get("appsec_token"):
        try:
            note = _from_sourcecraft(ctx, stats)
        except AccessDenied:
            appsec_error = "нет прав SourceCraft на просмотр AppSec этого репозитория"
        except ApiError as exc:
            appsec_error = f"SourceCraft AppSec недоступен (HTTP {exc.status})"
        except ValueError as exc:
            appsec_error = str(exc)
    if not stats.findings and uploads:
        note = _from_uploads(stats, uploads)
    elif not stats.findings and pulls:
        comment_count = sum(p.appsec_comments or 0 for p in pulls.items)
        if comment_count:
            stats.source = "pr_comments"
            return CollectorResult(
                "security", SourceStatus.NOT_APPLICABLE, stats,
                facts=[fact("security.appsec_comment_count", comment_count, "pulls", ctx.url("/pull-requests"))],
                note=(f"в PR найдено {comment_count} комментариев AppSec, но критичность и статус "
                      "уязвимостей неизвестны; комментарии не входят в Security Score"),
            )
    if not stats.findings:
        if stats.scanning_enabled and stats.source != "sbom" and stats.last_scan_at is None:
            return CollectorResult("security", SourceStatus.NOT_APPLICABLE, stats,
                                   note="дата сканирования в выгрузке не указана; отсутствие находок не подтверждено")
        if stats.scanning_enabled and stats.source != "sbom":
            facts = [
                fact("security.open_by_severity", {}, "security", ctx.url("/security/overview")),
                fact("security.source", stats.source, "security", ctx.url("/security/overview")),
            ]
            return CollectorResult("security", SourceStatus.OK, stats, facts=facts, note=note or f"источник: {stats.source}, открытых findings нет")
        status = SourceStatus.ACCESS_RESTRICTED if appsec_error and "нет прав" in appsec_error else SourceStatus.NOT_APPLICABLE
        facts = ([fact("security.prior_open_count", stats.prior_open_count, "security", ctx.url("/security/overview"))]
                 if stats.current_head_unverified else [])
        return CollectorResult("security", status, stats, facts=facts, note=note or appsec_error or NO_DATA_NOTE)
    for finding in stats.findings:
        if finding.status == "resolved":
            stats.resolved_90d += 1
        elif finding.status == "open":
            stats.open_by_severity[finding.severity] = stats.open_by_severity.get(finding.severity, 0) + 1
            if finding.kind == "secret":
                stats.open_secrets += 1
    facts = [
        fact("security.open_by_severity", stats.open_by_severity, "security", ctx.url("/security/overview")),
        fact("security.source", stats.source, "security", ctx.url("/security/overview")),
    ]
    status = SourceStatus.PARTIAL if stats.source == "sourcecraft_appsec" else SourceStatus.OK
    return CollectorResult("security", status, stats, facts=facts, note=note or f"источник: {stats.source}")
