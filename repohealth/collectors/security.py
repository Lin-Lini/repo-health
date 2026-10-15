"""Security из SourceCraft AppSec или проверяемых выгрузок; PR-комментарии — лишь наблюдение."""
from __future__ import annotations

from datetime import UTC, datetime

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import PullsStats, SecurityFinding, SecurityStats, SourceStatus
from repohealth.sourcecraft.client import AccessDenied, ApiError, SourceCraftClient

NO_DATA_NOTE = ("подтверждённые результаты AppSec недоступны; отсутствие записей не означает "
                "отсутствие уязвимостей")
APPSEC_PAGE_LIMIT = 100
OPEN_STATUSES = ["OPEN", "TRIAGE_IN_PROGRESS", "TRIAGED_TP", "FIX_IN_PROGRESS"]
SEVERITIES = {"LOW": "low", "MEDIUM": "medium", "HIGH": "high", "CRITICAL": "critical"}
ENGINES = {"SECRETS": "secret", "SCA": "sca", "SAST": "sast", "DAST": "dast"}


def _scan_groups(client: SourceCraftClient, repo_id: str, scan_uuid: str,
                 *, severity: str | None = None, engine: str | None = None) -> list[dict]:
    """Read a complete filtered scan result; a partial page cannot prove absence."""
    page_token: str | None = None
    seen_tokens: set[str] = set()
    groups: list[dict] = []
    for _ in range(APPSEC_PAGE_LIMIT):
        params: dict[str, object] = {
            "gitRepo": repo_id, "scanUuid": scan_uuid, "pageSize": 100,
            "status": OPEN_STATUSES,
        }
        if severity:
            params["severity"] = severity
        if engine:
            params["type"] = engine
        if page_token:
            params["pageToken"] = page_token
        response = client.get("/v1/defect-groups", params)
        if not isinstance(response, dict) or not isinstance(response.get("data"), list):
            raise ValueError("неожиданный формат ответа SourceCraft AppSec")
        groups.extend(response["data"])
        token = response.get("nextPageToken") or None
        if not token:
            total = response.get("totalSize")
            if isinstance(total, int) and total != len(groups):
                raise ValueError("SourceCraft AppSec вернул неполный список находок")
            return groups
        if not isinstance(token, str) or token in seen_tokens:
            raise ValueError("SourceCraft AppSec повторил токен страницы")
        seen_tokens.add(token)
        page_token = token
    raise ValueError("список SourceCraft AppSec превысил лимит страниц")


def _group_ids(groups: list[dict]) -> set[str]:
    ids = [str(group.get("uuid") or "") for group in groups if isinstance(group, dict)]
    if not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("SourceCraft AppSec вернул находки без уникального UUID")
    return set(ids)


def _scan_time(value: object) -> datetime | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    # The OpenAPI field is int64 without a declared unit. Accept ordinary Unix
    # seconds and milliseconds, but reject implausible dates rather than scoring.
    timestamp = value / 1000 if value >= 100_000_000_000 else value
    try:
        parsed = datetime.fromtimestamp(timestamp, UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return parsed if 2000 <= parsed.year <= 2100 else None


def _from_sourcecraft(ctx: Context, stats: SecurityStats) -> str | None:
    """Tie AppSec groups to a finished scan of the current HEAD.

    The documented group response encodes severity, status and engine as numbers
    without publishing their numeric mapping. Query by named filters instead of
    guessing enum values. Never persist codeBlock or other raw response fields.
    """
    token = ctx.extra.get("appsec_token")
    if not token or not ctx.meta.id:
        return None
    with SourceCraftClient(token, base_url=ctx.settings.sc_appsec_base,
                           rps=ctx.settings.sc_rate_limit_rps,
                           timeout=ctx.settings.sc_timeout_s,
                           max_retries=ctx.settings.sc_max_retries,
                           redis_url=getattr(ctx.settings, "redis_url", None)) as client:
        summary = client.get("/v1/scans/latest", {"gitRepo": ctx.meta.id})
        scan_uuid = summary.get("uuid") if isinstance(summary, dict) else None
        if not isinstance(scan_uuid, str) or not scan_uuid:
            raise ValueError("SourceCraft AppSec не подтвердил последнее сканирование")
        scan = client.get(f"/v1/scans/{scan_uuid}", {"gitRepo": ctx.meta.id})
        if not isinstance(scan, dict) or scan.get("uuid") != scan_uuid:
            raise ValueError("SourceCraft AppSec вернул несогласованные данные сканирования")
        if scan.get("status") != "FINISHED":
            return "последнее сканирование SourceCraft AppSec не завершено успешно"
        if not ctx.meta.head_sha or scan.get("commitHash") != ctx.meta.head_sha:
            stats.current_head_unverified = True
            return "последнее сканирование SourceCraft AppSec относится к другому коммиту"
        finished = _scan_time(scan.get("timeFinished"))
        if finished is None:
            raise ValueError("SourceCraft AppSec не вернул дату завершения сканирования")
        stats.last_scan_at = finished

        groups = _scan_groups(client, ctx.meta.id, scan_uuid)
        group_ids = _group_ids(groups)
        classified: dict[str, str] = {}
        if groups:
            for label, severity in SEVERITIES.items():
                for group_id in _group_ids(_scan_groups(client, ctx.meta.id, scan_uuid, severity=label)):
                    if group_id not in group_ids or group_id in classified:
                        raise ValueError("SourceCraft AppSec вернул несогласованную критичность")
                    classified[group_id] = severity
            if set(classified) != group_ids:
                raise ValueError("SourceCraft AppSec вернул находки с неизвестной критичностью")
            kinds: dict[str, str] = {}
            for label, kind in ENGINES.items():
                for group_id in _group_ids(_scan_groups(client, ctx.meta.id, scan_uuid, engine=label)):
                    if group_id not in group_ids or group_id in kinds:
                        raise ValueError("SourceCraft AppSec вернул несогласованный тип находки")
                    kinds[group_id] = kind
            if set(kinds) != group_ids:
                raise ValueError("SourceCraft AppSec вернул находки с неизвестным типом")
        else:
            kinds = {}

    findings: list[SecurityFinding] = []
    for raw in groups:
        group_id = str(raw["uuid"])
        location = str(raw.get("fileName") or "")
        if location and isinstance(raw.get("startLine"), int) and raw["startLine"] > 0:
            location += f":{raw['startLine']}"
        detected_at = _scan_time(raw.get("latestTimeFound"))
        findings.append(SecurityFinding(
            severity=classified[group_id], kind=kinds.get(group_id, "other"),
            status="open", title=str(raw.get("ruleName") or ""),
            location=location, detected_at=detected_at,
        ))
    stats.verified_commit_sha = ctx.meta.head_sha
    stats.open_findings_complete = True
    stats.source = "sourcecraft_appsec"
    stats.findings = findings
    stats.scanning_enabled = True
    return (f"SourceCraft AppSec: успешный скан текущего коммита {stats.last_scan_at:%d.%m.%Y}; "
            f"открытых групп: {len(findings)}. Доля исправленных за 90 дней недоступна")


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
    # A verified clean AppSec scan is still authoritative. Its empty findings
    # must not be replaced by an older user upload or by PR comment counts.
    if not stats.scanning_enabled and uploads:
        note = _from_uploads(stats, uploads)
    elif not stats.scanning_enabled and pulls:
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
            status = SourceStatus.OK
            return CollectorResult("security", status, stats, facts=facts,
                                   note=note or f"источник: {stats.source}, открытых findings нет")
        status = SourceStatus.ACCESS_RESTRICTED if appsec_error and (
            "нет прав" in appsec_error or "HTTP 401" in appsec_error or "HTTP 403" in appsec_error
        ) else SourceStatus.NOT_APPLICABLE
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
    status = SourceStatus.OK
    return CollectorResult("security", status, stats, facts=facts, note=note or f"источник: {stats.source}")
