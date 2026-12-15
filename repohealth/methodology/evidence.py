"""Version 2: fixed evidence budgets, explicit applicability, no missing-data bonus.

Bounds describe missing observations, not sampling confidence or defect probability.
Thresholds and weights are declared policy choices, documented in the research note.
"""
from __future__ import annotations

from datetime import UTC, datetime

from repohealth.methodology.metrics import _days, _recent, _sort_dt
from repohealth.snapshot.models import Snapshot, SourceStatus


def prepare(snap: Snapshot, raw: dict, ev: dict, meth: dict, now: datetime) -> dict[str, str]:
    """Refresh changed definitions; return only *proven* not-applicable reasons."""
    na: dict[str, str] = {}
    minimum = int(meth["min_sample_size"])
    # A truncated findings list proves observed risks, not a complete risk sum.
    # Keep critical/secret flags for caps and actions, but do not score it clean.
    sec = snap.security
    verified = bool(snap.source_status("security") in (SourceStatus.OK, SourceStatus.PARTIAL) and sec and sec.source == "sourcecraft_appsec" and sec.verified_commit_sha
                    and sec.verified_commit_sha == snap.meta.head_sha and not sec.current_head_unverified
                    and sec.scanning_enabled and _recent(now, sec.last_scan_at, int(meth["max_security_scan_age_days"]))
                    and _sort_dt(sec.last_scan_at) <= _sort_dt(now))
    raw["security.verified_current_scan"] = verified
    if not verified:
        # Preserve reported facts for diagnostics; only verified evidence can
        # contribute a security score or a confirmed-risk ceiling.
        if sec and sec.source != "pr_comments":
            raw["security.scan_unverified"] = True
    raw["security.findings_complete"] = bool(verified and snap.source_status("security") == SourceStatus.OK
        and sec.open_findings_complete and all(f.status in {"open", "resolved"}
            and f.severity in {"low", "medium", "high", "critical"}
            and f.kind in {"sca", "sast", "secret", "dast"} for f in sec.findings))
    if verified and not raw["security.findings_complete"]:
        # Observed risks still constrain the result, even in a truncated list.
        raw["security.open_weighted"] = None
    git = snap.git if snap.source_status("git") in (SourceStatus.OK, SourceStatus.PARTIAL) else None
    changed_at = git.last_change_at if git and git.last_change_checked else None
    raw["activity.days_since_last_commit"] = (_days(now, changed_at) if changed_at
        and _sort_dt(changed_at) <= _sort_dt(now) else None)
    raw["activity.last_commit_confirmed"] = raw["activity.days_since_last_commit"] is not None
    ev["activity.days_since_last_commit"] = ["git.last_change_at"]
    files = snap.files if snap.source_status("files") in (SourceStatus.OK, SourceStatus.PARTIAL) else None
    if files:
        if files.readme_readable and (files.readme.present or files.inventory_complete):
            readme = files.readme
            sections = set(readme.content_sections or [])
            # Length, badges and repeated headings cannot buy points.
            raw["docs.readme_present"] = readme.present
            raw["docs.readme_quality"] = (sum([
                readme.present, "description" in sections,
                "usage" in sections, bool(sections & {"install", "run", "build"}),
            ]) / 4) if readme.present else 0.0
            if readme.present and (readme.content_sections is None or readme.content_detection_version < 2):
                raw["docs.readme_quality"] = None
        raw["code.quality_tooling"] = (int(bool(files.linters)) if files.inventory_complete or files.linters else None)
        required = files.lockfile_required_manifests
        if files.inventory_complete and (required == [] or (required is None and not files.dependency_manifests)):
            na["code.lockfile"] = "В полном инвентаре нет зависимостей, требующих lockfile"
    if snap.meta.visibility != "public":
        na["docs.license"] = "Публичное распространение не заявлено"
    code = snap.code if snap.source_status("code") in (SourceStatus.OK, SourceStatus.PARTIAL) else None
    raw["code.tests_ratio"] = (bool(code.test_definition_files) if code and code.test_definition_files is not None
        and (code.test_definition_files > 0 or (not code.truncated and code.test_detection_complete)) else None)
    ev["code.tests_ratio"] = ["code.test_definition_files"]
    # A filename or historical run cannot establish the current configuration.
    raw["ci.config_present"] = files.ci_config_valid if files else None
    raw["ci.pr_trigger"] = (False if files and files.ci_config_valid is False else
        bool(snap.ci and "pull_request" in snap.ci.config_triggers)
        if files and files.ci_config_valid is True and snap.ci is not None else None)

    ev["ci.config_present"] = ev["ci.pr_trigger"] = ["files.ci_config_valid"]

    # Only a dated run is a run observation. Merge-check workflows are not
    # independent runs and do not establish a representative success rate.
    runs = []
    if snap.ci and snap.source_status("ci") == SourceStatus.OK:
        unique = {}
        conflicts = set()
        for run in snap.ci.runs:
            if not run.slug or run.slug == "None":
                continue
            if run.slug in unique and unique[run.slug] != run:
                conflicts.add(run.slug)
            unique[run.slug] = run
        runs = [r for slug, r in unique.items() if slug not in conflicts
                and r.status in {"success", "failed", "timeout"}
                and _recent(now, r.created_at, int(meth["max_ci_run_age_days"]))
                and _sort_dt(r.created_at) <= _sort_dt(now)
                and (r.finished_at is None or _sort_dt(r.created_at) <= _sort_dt(r.finished_at) <= _sort_dt(now))]
        runs = sorted(runs, key=lambda r: (_sort_dt(r.created_at), r.slug))[-30:]
    raw["ci.sample_size"] = len(runs)
    raw["ci.last_status_ok"] = runs[-1].status == "success" if runs else None
    raw["ci.recent_failures"] = sum(r.status != "success" for r in runs[-5:]) if runs else None
    raw["ci.success_rate"] = sum(r.status == "success" for r in runs) / len(runs) if len(runs) >= minimum else None
    raw["ci.last5_all_failed"] = len(runs) >= 5 and all(r.status != "success" for r in runs[-5:])
    if raw.get("ci.config_present") is False and not runs and files and files.inventory_complete and snap.source_status("tree") == SourceStatus.OK:
        raw["ci.pr_trigger"] = False
    ev["ci.success_rate"] = ["ci.runs_seen"]

    iss = snap.issues
    status = snap.source_status("issues")
    if iss is not None and not iss.items and iss.total_seen == 0 and status in (SourceStatus.OK, SourceStatus.NOT_APPLICABLE):
        for spec in meth["metrics"]:
            if spec["category"] == "issues":
                na[spec["id"]] = "Полный список issues пуст: процесс ещё не наблюдался"
    raw["issues.response_within_7d"] = None
    raw["issues.response_sample_size"] = 0
    if iss and iss.items and status == SourceStatus.OK:
        unique_slugs = {i.slug for i in iss.items if i.slug and i.slug != "None"}
        valid = len(unique_slugs) == len(iss.items) and all(
            i.status_type in {"initial", "in_progress", "completed", "cancelled"}
            and _sort_dt(i.created_at) <= _sort_dt(now) for i in iss.items)
        if not valid:
            for key in ("issues.stale_share", "issues.triage_usage"):
                raw[key] = None
            return na
        open_items = [i for i in iss.items if i.status_type in {"initial", "in_progress"}]
        if not open_items:
            na["issues.stale_share"] = "Нет открытых issues"
        elif len(open_items) < minimum:
            raw["issues.stale_share"] = None
        if len(iss.items) < minimum:
            raw["issues.triage_usage"] = None
        # A fixed deadline avoids treating right-censored waits as completed
        # response durations. Require the entire eligible cohort, not a sample
        # biased towards currently open issues by the comments collector.
        cohort = [i for i in iss.items if 7 <= (_days(now, i.created_at) or 0) <= 180
                  and i.status_type != "cancelled"]
        raw["issues.response_sample_size"] = len(cohort)
        complete = all(i.comments_complete and i.response_checked and (
            i.first_response_hours is None or 0 <= i.first_response_hours <= (_days(now, i.created_at) or 0) * 24
        ) for i in cohort)
        if len(cohort) >= minimum and complete:
            raw["issues.response_within_7d"] = sum(
                i.first_response_hours is not None and 0 <= i.first_response_hours <= 168 for i in cohort
            ) / len(cohort)
        ev["issues.response_within_7d"] = ["issues.open", "issues.closed"]
    # Keep the old duration proxy available only as historical diagnostics.
    raw["issues.response_definition"] = "non-author human response within 7d; complete cohort aged 7–180d"
    return na


def evaluate(snap: Snapshot, raw: dict, evidence: dict, meth: dict, now: datetime,
             overrides: dict | None, with_recommendations: bool):
    from repohealth.methodology.engine import (
        CategoryResult,
        MetricResult,
        ScoreResult,
        _eval,
        _metric_reason,
        _mref,
        _no_data_reason,
        normalize,
    )

    na = prepare(snap, raw, evidence, meth, now)
    if overrides:
        verified_scan = raw.get("security.verified_current_scan")
        complete_findings = raw.get("security.findings_complete")
        raw.update(overrides)
        # What-if can change measured outcomes, never fabricate provenance.
        raw["security.verified_current_scan"] = verified_scan
        raw["security.findings_complete"] = complete_findings
    empty = snap.meta.is_empty or snap.size_class == "empty"
    norms = {s["id"]: normalize(raw.get(s["id"]), s["normalize"]) for s in meth["metrics"]}
    if not raw.get("security.verified_current_scan"):
        for spec in meth["metrics"]:
            if spec["category"] == "security":
                norms[spec["id"]] = None
    categories = {}
    no_data = []
    basis = []
    flags = ["empty_repository"] if empty else []
    for cid, spec in meth["categories"].items():
        metrics = []
        for s in (s for s in meth["metrics"] if s["category"] == cid):
            mid = s["id"]
            n = norms[mid] if mid not in na and not empty else None
            state = "not_applicable" if mid in na else "observed" if n is not None else "unknown"
            reason = na.get(mid, "")
            if state == "unknown":
                reason = _no_data_reason(snap, cid, raw) if snap.source_status(
                    {"code_health": "code", "activity": "git", "docs": "files"}.get(cid, cid)
                ) not in (SourceStatus.OK, SourceStatus.PARTIAL) else _metric_reason(snap, mid)
                if cid == "security" and not raw.get("security.verified_current_scan"):
                    reason = (_no_data_reason(snap, cid, raw) if snap.security and snap.security.source == "pr_comments"
                              else "Нет подтверждённого актуального скана текущего коммита из SourceCraft AppSec")
                if cid == "activity" and raw.get("activity.days_since_last_commit") is None:
                    reason = "Не подтверждена дата последнего коммита с изменением файлов"
                if mid == "ci.config_present":
                    reason = "Не проверено содержимое текущей конфигурации SourceCraft CI"
                if mid == "code.tests_ratio":
                    reason = "Объявления тестов не проверены полностью или язык не поддерживается детектором"
                if mid == "ci.success_rate":
                    reason = f"Нужны ≥{meth['min_sample_size']} завершённых датированных прогонов за {meth['max_ci_run_age_days']} дней; доступно {raw['ci.sample_size']}"
                if mid.startswith("issues."):
                    reason = f"Недостаточная выборка или не подтверждена полнота списка/комментариев; минимум {meth['min_sample_size']} наблюдений"
                no_data.append({"id": mid, "category": cid, "title": s["title"], "reason": reason})
            metrics.append(MetricResult(mid, cid, s["title"], s.get("unit", ""), s.get("display", "plain"),
                                        float(s["weight"]), raw.get(mid), n, None, evidence.get(mid, []), state, reason))
            basis.append([mid, state])
        applicable = [m for m in metrics if m.state != "not_applicable"]
        weight = sum(m.weight for m in applicable)
        known = sum(m.weight for m in applicable if m.norm is not None)
        cov = known / weight if weight else 0.0
        lo = sum(m.weight * m.norm for m in applicable if m.norm is not None) * 100 / weight if weight else 0.0
        hi = lo + 100 * (weight - known) / weight if weight else 0.0
        for m in applicable:
            m.contribution = m.weight / weight * m.norm * 100 if m.norm is not None else None
        status = "empty" if empty else "not_applicable" if not applicable else "ok" if cov >= meth["min_category_coverage"] else "no_data"
        c = CategoryResult(cid, spec["title"], float(spec["weight"]), status, None, round(lo, 2), round(cov, 4), metrics)
        for gate in meth.get("gates", []):
            if (cid != "security" or raw.get("security.verified_current_scan")) and gate["category"] == cid and _eval(gate["when"], raw, norms, {}):
                c.gates.append({"id": gate["id"], "title": gate["title"], "cap": gate["cap"], "applied": hi > gate["cap"]})
                lo, hi = min(lo, gate["cap"]), min(hi, gate["cap"])
        if cid == "security" and not raw.get("security.findings_complete"):
            # Unobserved findings may also activate a category-level ceiling.
            lo = min([lo] + [g["cap"] for g in meth.get("gates", []) if g["category"] == cid])
        c.lower = round(lo, 1) if applicable and not empty else None
        c.upper = round(hi, 1) if applicable and not empty else None
        c.score = c.lower if status == "ok" else None
        c.reason = ("; ".join(sorted(set(na[m.id] for m in metrics))) if not applicable else
                    "; ".join(dict.fromkeys(m.reason for m in metrics if m.state == "unknown")) if status == "no_data" else
                    "Подтверждённый минимум; неизвестная часть расширяет диапазон" if cov < 1 else "")
        categories[cid] = c

    applicable = [c for c in categories.values() if c.status != "not_applicable"]
    denominator = sum(c.weight for c in applicable)
    coverage = sum(c.weight * c.coverage for c in applicable) / denominator if denominator else 0.0
    lo = sum(c.weight * (c.lower or 0) for c in applicable) / denominator if denominator else 0.0
    hi = sum(c.weight * (c.upper or 0) for c in applicable) / denominator if denominator else 100.0
    risks = []
    for gate in meth.get("global_gates", []):
        if raw.get("security.verified_current_scan") and _eval(gate["when"], raw, norms, {}):
            risks.append({"id": gate["id"], "title": gate["title"], "cap": gate["cap"]})
            lo, hi = min(lo, gate["cap"]), min(hi, gate["cap"])
            flags.append(gate.get("flag", "critical_risk"))
    # A missing scan may reveal a non-compensatory risk. Without this adjustment,
    # a later observed secret could push the score *below* the promised lower bound.
    risk_unknown = not raw.get("security.findings_complete")
    if risk_unknown and meth.get("global_gates"):
        lo = min(lo, min(g["cap"] for g in meth["global_gates"]))
    reasons = []
    if coverage < meth["min_overall_coverage"]:
        reasons.append(f"охват {coverage:.0%} ниже {meth['min_overall_coverage']:.0%}")
    for cid in meth["required_categories"]:
        if categories[cid].status != "ok":
            reasons.append(f"не подтверждена категория «{categories[cid].title}»")
    if sum(c.status == "ok" for c in applicable) < meth["low_confidence_categories"]:
        reasons.append("подтверждено меньше трёх категорий")
    if empty:
        reasons = ["пустой репозиторий"]
    eligible = not reasons
    if not eligible and not empty:
        flags.append("insufficient_evidence")
    if raw.get("ci.access_restricted"):
        flags.append("ci_access_restricted")
    all_metrics = [m for c in categories.values() for m in c.metrics]
    assessment = {"kind": "evidence_bounds", "lower": None if empty else round(lo, 1),
                  "upper": None if empty else round(hi, 1), "eligible": eligible, "reasons": reasons,
                  "basis": basis, "risks": risks, "risk_status_unknown": risk_unknown, "applicable_weight": denominator,
                  "context": {"contributors": "solo" if raw.get("activity.human_authors_365d") == 1 else "team_or_unknown",
                              "is_fork": snap.meta.is_fork, "scope": "observed SourceCraft repository practices"}}
    result = ScoreResult(str(meth["version"]), round(lo, 1) if eligible else None, round(coverage, 4),
                         round(coverage * 100, 1), categories, raw, sorted(set(flags)),
                         [_mref(m) for m in all_metrics if m.norm is not None and m.norm >= meth["strengths_threshold"]],
                         [_mref(m) for m in all_metrics if m.norm is not None and m.norm <= meth["weaknesses_threshold"]],
                         [] if empty else no_data, computed_at=datetime.now(UTC), assessment=assessment)
    if with_recommendations and not empty:
        from repohealth.recommend.engine import recommend

        result.recommendations = recommend(snap, result, methodology=meth, now=now)
        for c in categories.values():
            if c.coverage < 1 and c.status != "not_applicable":
                actions = {
                    "security": "Получите актуальный отчёт сканирования текущего коммита и проверьте доступ к AppSec.",
                    "code_health": "Выполните полный анализ кода и инвентаря файлов без усечения.",
                    "activity": "Повторите полный сбор Git-истории и проверьте источник сопровождения проекта.",
                    "docs": "Повторите чтение README и инвентаря файлов на текущем коммите.",
                    "ci": "Проверьте доступ к истории CI; для доли успеха нужны минимум пять завершённых прогонов за 90 дней.",
                    "issues": "Повторите сбор полного списка issues и комментариев; для долей нужны минимум пять наблюдений.",
                }
                result.recommendations.append({
                    "rule_id": f"evidence.{c.id}", "category": c.id, "severity": "medium", "effort": "low",
                    "title": f"Дополнить данные: {c.title}", "problem": c.reason or "Часть проверок не подтверждена",
                    "why": "Отсутствие данных не доказывает ни дефект, ни благополучие.",
                    "action": actions[c.id],
                    "evidence": [], "expected_delta": None, "delta_note": "Результат проверки заранее неизвестен.", "priority": 0.0,
                })
    return result
