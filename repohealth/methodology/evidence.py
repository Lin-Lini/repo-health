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
    if snap.source_status("security") == SourceStatus.PARTIAL:
        raw["security.open_weighted"] = None
    files = snap.files if snap.source_status("files") in (SourceStatus.OK, SourceStatus.PARTIAL) else None
    if files:
        if files.readme_readable and (files.readme.present or files.inventory_complete):
            readme = files.readme
            sections = set(readme.sections)
            # Length, badges and repeated headings cannot buy points.
            raw["docs.readme_quality"] = (sum([
                readme.present, bool(sections & {"description", "usage"}),
                "usage" in sections, bool(sections & {"install", "run", "build"}),
            ]) / 4) if readme.present else 0.0
        raw["code.quality_tooling"] = (int(bool(files.linters)) if files.inventory_complete or files.linters else None)
        required = files.lockfile_required_manifests
        if files.inventory_complete and (required == [] or (required is None and not files.dependency_manifests)):
            na["code.lockfile"] = "В полном инвентаре нет зависимостей, требующих lockfile"
    if snap.meta.visibility != "public":
        na["docs.license"] = "Публичное распространение не заявлено"
    if snap.code and snap.source_status("code") in (SourceStatus.OK, SourceStatus.PARTIAL) and snap.code.test_files:
        raw["code.tests_ratio"] = max(raw.get("code.tests_ratio") or 0, 0.0001)

    # Only a dated run is a run observation. Merge-check workflows are not
    # independent runs and do not establish a representative success rate.
    runs = []
    if snap.ci and snap.source_status("ci") == SourceStatus.OK:
        unique = {r.slug: r for r in snap.ci.runs if r.slug and r.status in {"success", "failed", "timeout"}
                  and _recent(now, r.created_at, int(meth["max_ci_run_age_days"]))}
        runs = sorted(unique.values(), key=lambda r: _sort_dt(r.created_at))[-30:]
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
        complete = all(i.comments_complete and i.response_checked for i in cohort)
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
        raw.update(overrides)
    empty = snap.meta.is_empty or snap.size_class == "empty"
    norms = {s["id"]: normalize(raw.get(s["id"]), s["normalize"]) for s in meth["metrics"]}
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
                if mid == "ci.success_rate":
                    reason = f"Нужны ≥{meth['min_sample_size']} завершённых датированных прогонов за 90 дней; доступно {raw['ci.sample_size']}"
                if mid.startswith("issues."):
                    reason = "Недостаточная выборка или не подтверждена полнота списка/комментариев; минимум 5 наблюдений"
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
            if gate["category"] == cid and _eval(gate["when"], raw, norms, {}):
                c.gates.append({"id": gate["id"], "title": gate["title"], "cap": gate["cap"], "applied": hi > gate["cap"]})
                lo, hi = min(lo, gate["cap"]), min(hi, gate["cap"])
        c.lower = round(lo, 1) if applicable and not empty else None
        c.upper = round(hi, 1) if applicable and not empty else None
        c.score = c.lower if status == "ok" else None
        c.reason = ("; ".join(sorted(set(na[m.id] for m in metrics))) if not applicable else
                    _no_data_reason(snap, cid, raw) if status == "no_data" else
                    "Подтверждённый минимум; неизвестная часть расширяет диапазон" if cov < 1 else "")
        categories[cid] = c

    applicable = [c for c in categories.values() if c.status != "not_applicable"]
    denominator = sum(c.weight for c in applicable)
    coverage = sum(c.weight * c.coverage for c in applicable) / denominator if denominator else 0.0
    lo = sum(c.weight * (c.lower or 0) for c in applicable) / denominator if denominator else 0.0
    hi = sum(c.weight * (c.upper or 0) for c in applicable) / denominator if denominator else 100.0
    risks = []
    for gate in meth.get("global_gates", []):
        if _eval(gate["when"], raw, norms, {}):
            risks.append({"id": gate["id"], "title": gate["title"], "cap": gate["cap"]})
            lo, hi = min(lo, gate["cap"]), min(hi, gate["cap"])
            flags.append("critical_risk")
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
                  "basis": basis, "risks": risks, "applicable_weight": denominator,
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
