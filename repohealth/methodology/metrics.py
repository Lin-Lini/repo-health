"""Сырые метрики из снапшота. Каждая функция возвращает значение или None («нет данных»).

Правило: None только когда данных действительно нет (источник недоступен или сущности не существует).
Установленный факт отсутствия (нет LICENSE, нет CI-конфига) — это число, а не None.
"""
from __future__ import annotations

from datetime import UTC, datetime
from statistics import median
from typing import Any

from repohealth.snapshot.models import Snapshot, SourceStatus

SEVERITY_WEIGHT = {"critical": 10.0, "high": 5.0, "medium": 2.0, "low": 0.5, "unknown": 1.0}


def _days(now: datetime, dt: datetime | None) -> float | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return max(0.0, (now - dt).total_seconds() / 86400)


def _recent(now: datetime, dt: datetime | None, max_age_days: int) -> bool:
    if dt is None:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    age = (now - dt).total_seconds() / 86400
    return -1 <= age <= max_age_days  # допускаем не более суток рассинхронизации часов


def _ok(snap: Snapshot, source: str) -> bool:
    st = snap.source_status(source)
    return st in (SourceStatus.OK, SourceStatus.PARTIAL)


def _sort_dt(value: datetime | str | None) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    parsed = _parse(value)
    return parsed or datetime.min.replace(tzinfo=UTC)


def compute_raw(snap: Snapshot, now: datetime | None = None, *, max_security_scan_age_days: int = 90,
                max_ci_run_age_days: int = 90) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Возвращает (raw-метрики, evidence: id метрики → ключи фактов)."""
    now = now or datetime.now(UTC)
    raw: dict[str, Any] = {}
    ev: dict[str, list[str]] = {}

    # ---------- Security ----------
    if snap.security and snap.security.current_head_unverified:
        raw["security.current_head_unverified"] = True
        raw["security.prior_open_count"] = snap.security.prior_open_count
    sec = snap.security if _ok(snap, "security") and snap.security and snap.security.source != "pr_comments" else None
    scan_age = _days(now, sec.last_scan_at) if sec else None
    # Open SourceCraft findings refer to the current HEAD; an undated uploaded
    # report does not prove either a current finding or a clean scan.
    current_appsec_findings = bool(sec and sec.source == "sourcecraft_appsec" and scan_age is None
                                   and any(f.status == "open" for f in sec.findings))
    scan_verified = _recent(now, sec.last_scan_at, max_security_scan_age_days) if sec else False
    if sec and (sec.findings or sec.scanning_enabled) and (scan_verified or current_appsec_findings):
        open_f = [f for f in sec.findings if f.status == "open"]
        raw["security.open_weighted"] = sum(SEVERITY_WEIGHT.get(f.severity, 1.0) for f in open_f)
        raw["security.open_critical"] = sum(1 for f in open_f if f.severity == "critical")
        nonsecret = [f for f in open_f if f.kind != "secret"]
        raw["security.open_noncritical_nonsecret"] = sum(1 for f in nonsecret if f.severity != "critical")
        raw["security.open_high_nonsecret"] = sum(1 for f in nonsecret if f.severity == "high")
        resolved = [f for f in sec.findings if f.status == "resolved" and f.resolved_at and _days(now, f.resolved_at) <= 90]
        total_recent = len(resolved) + len(open_f)
        # The SourceCraft defect-groups endpoint is queried for OPEN only; it cannot
        # establish how many findings were resolved in the last 90 days.
        raw["security.resolved_ratio_90d"] = (
            None if sec.source == "sourcecraft_appsec"
            else len(resolved) / total_recent if total_recent else 1.0
        )
        raw["security.open_secrets"] = sum(1 for f in open_f if f.kind == "secret")
        raw["security.open_secrets_high"] = sum(
            1 for f in open_f if f.kind == "secret" and f.severity in ("high", "critical")
        )
        raw["security.scan_fresh"] = (_days(now, sec.last_scan_at) <= 30) if sec.last_scan_at else None
        ev["security.open_weighted"] = ["security.open_by_severity"]
    elif sec and (sec.findings or sec.scanning_enabled):
        raw["security.scan_unverified"] = True

    # ---------- Code health ----------
    code = snap.code if _ok(snap, "code") else None
    files = snap.files if _ok(snap, "files") else None
    tree = snap.tree if _ok(snap, "tree") else None
    if code and code.code_lines > 0:
        if not code.truncated:
            raw["code.todo_density"] = code.todo_total / code.code_lines * 1000
            ev["code.todo_density"] = ["code.todo_total", "code.lines"]
            if code.todo_total == 0:
                raw["code.todo_old_share"] = 0.0
            elif code.todo_blamed:
                raw["code.todo_old_share"] = (code.todo_old_180d or 0) / code.todo_blamed
            ev["code.todo_old_share"] = ["code.todo_old_180d"]
            raw["code.heavy_files_share"] = (code.large_files + code.binary_files) / max(code.files_scanned + code.files_skipped_large, 1)
        if code.test_files and code.truncated:
            raw["code.tests_ratio"] = 0.0001  # presence only; sample ratio is not representative
        elif code.test_files:
            raw["code.tests_ratio"] = code.test_lines / max(code.code_lines, 1)
        elif tree and tree.test_paths:
            raw["code.tests_ratio"] = 0.0001
        elif not code.truncated:
            raw["code.tests_ratio"] = 0.0
        if "code.tests_ratio" in raw:
            ev["code.tests_ratio"] = ["code.test_files", "tree.files"]
    if files:
        if files.lockfile_required_manifests is None:
            lockfile_present = bool(files.lockfiles) if files.dependency_manifests else None
        else:
            lockfile_present = not files.unlocked_manifests if files.lockfile_required_manifests else None
        raw["code.lockfile"] = lockfile_present if files.inventory_complete else None
        raw["code.linter_count"] = len(files.linters) if files.linters or files.inventory_complete else None
        tooling_count = len(files.linters) + (1 if files.editorconfig and "editorconfig" not in files.linters else 0)
        raw["code.quality_tooling"] = tooling_count if tooling_count or files.inventory_complete else None

    # ---------- Activity ----------
    git = snap.git if _ok(snap, "git") else None
    pulls = snap.pulls if _ok(snap, "pulls") else None
    rel = snap.releases if _ok(snap, "releases") else None
    raw["activity.no_releases_confirmed"] = snap.source_status("releases") == SourceStatus.NOT_APPLICABLE
    if git:
        raw["activity.days_since_last_commit"] = _days(now, git.last_commit_at)
        raw["activity.last_commit_confirmed"] = git.last_commit_at is not None
        raw["activity.meaningful_commits_90d"] = git.meaningful_commits_90d
        raw["activity.human_authors_365d"] = git.human_authors_365d
        raw["activity.bus_factor"] = git.bus_factor_365d if git.bus_factor_365d is not None else (0 if git.commits_365d == 0 else None)
        raw["activity.authenticity"] = git.activity_authenticity if git.commits_365d else None
        ev["activity.days_since_last_commit"] = ["git.last_commit_at"]
        ev["activity.meaningful_commits_90d"] = ["git.meaningful_commits_90d"]
        ev["activity.human_authors_365d"] = ["git.human_authors_365d"]
        ev["activity.bus_factor"] = ["git.bus_factor_365d"]
    if pulls is not None and snap.source_status("pulls") == SourceStatus.OK:
        merged = [p for p in pulls.items if p.status == "merged"]
        raw["activity.merged_prs_90d"] = sum(1 for p in merged if _days(now, p.updated_at or p.created_at) <= 90)
        raw["activity.pr_authors_365d"] = len({p.author for p in merged if _days(now, p.updated_at or p.created_at) <= 365 and p.author})
        ev["activity.merged_prs_90d"] = ["pulls.by_status"]
    if rel is not None:
        dates = [r.released_at for r in rel.items if r.released_at and r.status == "published"] + ([rel.latest_tag_at] if rel.latest_tag_at else [])
        raw["activity.release_recency_days"] = _days(now, max(dates)) if dates else None

    # ---------- Docs ----------
    if files:
        r = files.readme
        q = 0.0
        if r.present and r.length > 0:
            q = 0.2 + 0.6 * min(len([s for s in r.sections if s != "description"]), 5) / 5 + (0.2 if r.length >= 500 else 0.05 if r.length >= 200 else 0.0)
        raw["docs.readme_quality"] = round(min(q, 1.0), 3) if files.readme_readable and (r.present or files.inventory_complete) else None
        raw["docs.readme_length"] = (r.length if r.present else (0 if files.inventory_complete else None)) if files.readme_readable else None
        raw["docs.license"] = (1.0 if files.license_spdx else (0.7 if files.license_present else (0.0 if files.inventory_complete else None))) if snap.meta.visibility == "public" else None
        practices = sum([files.contributing, files.codeowners, files.changelog, files.security_md])
        raw["docs.practices"] = practices if files.inventory_complete else None
        policies = int(files.review_config) + int(files.branch_policy)
        raw["docs.sourcecraft_policies"] = policies if files.inventory_complete else None
        raw["docs.run_instructions"] = files.run_instructions if files.run_instructions or files.inventory_complete else None
        ev["docs.readme_quality"] = ["files.readme"]
        ev["docs.license"] = ["files.license"]
        ev["docs.practices"] = ["files.practices"]
        ev["docs.sourcecraft_policies"] = ["files.practices"]
    raw["docs.description"] = bool(snap.meta.description and len(snap.meta.description) >= 20)

    # ---------- CI ----------
    ci = snap.ci
    ci_status = snap.source_status("ci")
    config_present = (files.ci_config if files and (files.ci_config or files.inventory_complete) else None)
    if config_present is None and ci and ci.config_present is not None:
        config_present = ci.config_present
    if config_present is not None:
        raw["ci.config_present"] = config_present
        ev["ci.config_present"] = ["files.ci_config"]
    statuses: list[tuple[datetime | None, str]] = []
    durations: list[float] = []
    if ci and ci.runs:
        for run in ci.runs:
            if _recent(now, run.created_at, max_ci_run_age_days) and run.event_type in ("push", "schedule", "manual", "restart", ""):
                statuses.append((run.created_at, run.status))
            if _recent(now, run.created_at, max_ci_run_age_days) and run.started_at and run.finished_at:
                durations.append((run.finished_at - run.started_at).total_seconds() / 60)
        raw["ci.pr_trigger"] = any(r.event_type == "pr_update" for r in ci.runs) or ("pull_request" in (ci.config_triggers or []))
        ev["ci.success_rate"] = ["ci.runs_seen"]
    elif ci and ci.pr_workflow_statuses:
        for w in ci.pr_workflow_statuses:
            if w.get("disabled"):
                continue
            created_at = _parse(w.get("created_at"))
            if _recent(now, created_at, max_ci_run_age_days):
                statuses.append((created_at, w.get("status") or ""))
        raw["ci.pr_trigger"] = True
    elif ci and ci.config_triggers:
        raw["ci.pr_trigger"] = "pull_request" in ci.config_triggers
    final = [(d, s) for d, s in statuses if s in ("success", "failed", "timeout")]
    if ci and (ci.runs or ci.pr_workflow_statuses) and not statuses:
        raw["ci.run_history_stale"] = True
    final.sort(key=lambda x: _sort_dt(x[0]))
    last = final[-30:]
    if last:
        weights = [0.5 + 0.5 * i / max(len(last) - 1, 1) for i in range(len(last))]  # свежие важнее
        raw["ci.success_rate"] = round(sum(w for (_, s), w in zip(last, weights, strict=True) if s == "success") / sum(weights), 3)
        raw["ci.last_status_ok"] = last[-1][1] == "success"
        raw["ci.recent_failures"] = sum(s != "success" for _, s in last[-5:])
        flips = sum(1 for a, b in zip(last, last[1:], strict=False) if a[1] != b[1])
        raw["ci.flakiness"] = round(flips / max(len(last) - 1, 1), 3) if len(last) >= 5 else None
        raw["ci.last5_all_failed"] = len(last) >= 5 and all(s != "success" for _, s in last[-5:])
    elif config_present is False:
        raw["ci.success_rate"] = None
    if durations:
        raw["ci.duration_median_min"] = round(median(durations), 1)
    if ci_status == SourceStatus.ACCESS_RESTRICTED and not last and config_present is not False:
        raw["ci.access_restricted"] = True

    # ---------- Issues ----------
    iss = snap.issues if _ok(snap, "issues") else None
    if iss and iss.items and snap.source_status("issues") == SourceStatus.OK:
        open_items = [i for i in iss.items if i.status_type in ("initial", "in_progress")]
        if open_items:
            raw["issues.stale_share"] = round(sum(1 for i in open_items if _days(now, i.updated_at or i.created_at) > 60) / len(open_items), 3)
        else:
            raw["issues.stale_share"] = 0.0
        ev["issues.stale_share"] = ["issues.open"]
        sampled = [i for i in iss.items if i.comments is not None]
        resp: list[float] = []
        for i in sampled:
            if i.first_response_hours is not None:
                resp.append(i.first_response_hours)
            elif i.status_type in ("initial", "in_progress") and _days(now, i.created_at) > 7:
                # Pending issues contribute the time already waited, not an
                # invented fixed response time. It is a censored lower bound.
                resp.append(round(max(0.0, (now - i.created_at).total_seconds() / 3600), 2))
        raw["issues.first_response_median_h"] = round(median(resp), 1) if resp else None
        closed_recent = [i for i in iss.items if i.status_type == "completed" and i.closed_at and _days(now, i.closed_at) <= 180]
        durations_d = [max(0.0, (i.closed_at - i.created_at).total_seconds() / 86400) for i in closed_recent if i.closed_at]
        raw["issues.close_median_days"] = round(median(durations_d), 1) if durations_d else None
        created_90 = sum(1 for i in iss.items if _days(now, i.created_at) <= 90)
        closed_90 = sum(1 for i in iss.items if i.status_type in ("completed", "cancelled") and i.closed_at and _days(now, i.closed_at) <= 90)
        raw["issues.backlog_trend"] = round(closed_90 / created_90, 2) if created_90 else None
        raw["issues.triage_usage"] = round(sum(1 for i in iss.items if i.labels or i.assignee or i.priority not in ("", "normal")) / len(iss.items), 3)
        ev["issues.first_response_median_h"] = ["issues.open", "issues.closed"]

    return raw, ev


def _parse(v: Any) -> datetime | None:
    if not v or not isinstance(v, str) or v.startswith("0001-"):
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
