"""Контрольные сценарии методики (ТЗ 6.8): существенные проблемы заметно снижают Score, исправления повышают,
отсутствие данных не считается дефектом, второстепенные показатели не доминируют, расчёт детерминирован."""
from datetime import timedelta

from repohealth.methodology.engine import METHODOLOGY_PATH, _eval, load_methodology
from repohealth.methodology.engine import score_snapshot as evaluate_snapshot
from repohealth.methodology.metrics import compute_raw
from repohealth.snapshot.models import Coverage, FilesStats, ReleasesStats, SecurityFinding, SecurityStats, SourceStatus
from tests.scenarios.factory import NOW, healthy, na


def score_snapshot(*args, **kwargs):
    """Frozen v1.6 regression suite; v2 behavior is tested in test_evidence_methodology.py."""
    kwargs.setdefault("methodology", load_methodology(str(METHODOLOGY_PATH.with_name("legacy-1.6.yaml"))))
    return evaluate_snapshot(*args, **kwargs)


def score(snap):
    return score_snapshot(snap, now=NOW)


def test_healthy_baseline_is_high():
    r = score(healthy())
    assert r.total is not None and r.total >= 85, r.total
    assert r.confidence == 1.0 and not r.flags


def test_snapshot_score_is_anchored_to_collection_time():
    snap = healthy()
    snap.git.last_commit_at = NOW - timedelta(days=80)
    snap.git.commits_90d = 3
    snap.git.meaningful_commits_90d = 3
    anchored = score_snapshot(snap)
    assert anchored.total == score_snapshot(snap, now=NOW).total
    assert anchored.raw == score_snapshot(snap, now=NOW).raw
    assert anchored.raw != score_snapshot(snap, now=NOW + timedelta(days=60)).raw


def test_expression_boolean_logic_short_circuits():
    assert _eval("True or raw['missing'] > 0", {}, {}, {}) is True
    assert _eval("False and raw['missing'] > 0", {}, {}, {}) is False


def test_critical_vulnerability_drops_security_and_total():
    base = score(healthy())
    snap = healthy()
    snap.security = SecurityStats(source="upload", findings=[SecurityFinding(severity="critical", kind="sca", status="open"), SecurityFinding(severity="critical", kind="sca", status="open")], last_scan_at=NOW)
    r = score(snap)
    assert r.categories["security"].score <= 25
    assert base.total - r.total >= 8
    assert any(g["id"] == "gate.security.critical_open" for g in r.categories["security"].gates)
    assert r.recommendations[0]["rule_id"] == "sec.critical_open" and r.recommendations[0]["expected_delta"] > 0


def test_low_severity_secret_finding_requests_review_without_critical_gate():
    snap = healthy()
    snap.security = SecurityStats(source="sourcecraft_appsec", findings=[
        SecurityFinding(severity="low", kind="secret", status="open", title="generic-api-key"),
    ], last_scan_at=NOW)
    result = score(snap)
    assert result.raw["security.resolved_ratio_90d"] is None
    assert all(g["id"] != "gate.security.secret_open" for g in result.categories["security"].gates)
    rec = next(r for r in result.recommendations if r["rule_id"] == "sec.secret_open")
    assert rec["severity"] == "medium"
    assert "Проверить" in rec["title"]


def test_noncritical_appsec_findings_receive_recommendation_without_false_score_promise():
    snap = healthy()
    snap.security = SecurityStats(source="sourcecraft_appsec", findings=[
        SecurityFinding(severity="medium", kind="sast", status="open") for _ in range(4)
    ] + [SecurityFinding(severity="low", kind="sca", status="open")])
    result = score(snap)
    rec = next(r for r in result.recommendations if r["rule_id"] == "sec.appsec_open")
    assert "5 открытых" in rec["title"]
    assert rec["expected_delta"] is None  # API не подтверждает чистый скан без новой даты
    assert "сканирования" in rec["delta_note"]


def test_appsec_high_findings_have_higher_recommendation_severity():
    snap = healthy()
    snap.security = SecurityStats(source="upload", last_scan_at=NOW, findings=[
        SecurityFinding(severity="high", kind="sca", status="open"),
        SecurityFinding(severity="medium", kind="sast", status="open"),
    ])
    result = score(snap)
    rec = next(r for r in result.recommendations if r["rule_id"] == "sec.appsec_open")
    assert rec["severity"] == "high"
    assert rec["expected_delta"] is not None and rec["expected_delta"] > 0


def test_stale_appsec_findings_prompt_rescan_without_claiming_current_vulnerabilities():
    snap = healthy()
    snap.security = SecurityStats(current_head_unverified=True, prior_open_count=40)
    snap.coverage["security"] = na("находки относятся к предыдущему коммиту")
    result = score(snap)
    assert result.categories["security"].status == "no_data"
    rec = next(r for r in result.recommendations if r["rule_id"] == "sec.refresh_scan")
    assert rec["expected_delta"] is None
    assert "текущего коммита" in rec["title"]
    assert all(r["rule_id"] != "sec.appsec_open" for r in result.recommendations)


def test_quiet_project_gets_maintenance_status_advice_without_synthetic_score_delta():
    snap = healthy()
    snap.git.last_commit_at = NOW - timedelta(days=150)
    snap.git.commits_90d = 0
    snap.git.meaningful_commits_90d = 0
    result = score(snap)
    rec = next(r for r in result.recommendations if r["rule_id"] == "activity.maintenance_status")
    assert rec["expected_delta"] is None
    assert "README" in rec["action"]


def test_fixing_vulnerability_restores_score():
    snap = healthy()
    snap.security = SecurityStats(source="upload", findings=[SecurityFinding(severity="critical", kind="sca", status="open")], last_scan_at=NOW)
    broken = score(snap)
    snap.security.findings[0].status = "resolved"
    snap.security.findings[0].resolved_at = NOW - timedelta(days=1)
    fixed = score(snap)
    assert fixed.total > broken.total and fixed.categories["security"].score > 80


def test_ci_failing_five_times_caps_ci():
    snap = healthy()
    for run in snap.ci.runs[:5]:
        run.status = "failed"
    r = score(snap)
    assert r.categories["ci"].score <= 30
    assert any(rec["rule_id"] == "ci.failing" for rec in r.recommendations)


def test_old_ci_failures_do_not_prompt_action_after_five_green_runs():
    snap = healthy()
    for run in snap.ci.runs[5:]:
        run.status = "failed"
    result = score(snap)
    assert result.categories["ci"].score < score(healthy()).categories["ci"].score
    assert all(rec["rule_id"] != "ci.unstable" for rec in result.recommendations)


def test_docs_improvements_raise_docs():
    snap = healthy()
    snap.files.readme.sections = []
    snap.files.readme.length = 100
    snap.files.license_present, snap.files.license_spdx = False, None
    poor = score(snap)
    assert poor.categories["docs"].score <= 65
    assert not poor.categories["docs"].gates
    assert any(rec["rule_id"] == "docs.readme_short" for rec in poor.recommendations)
    good = score(healthy())
    assert good.categories["docs"].score - poor.categories["docs"].score >= 30


def test_missing_readme_keeps_a_single_hard_limit():
    snap = healthy()
    snap.files.readme.present = False
    snap.files.readme.length = 0
    result = score(snap)
    assert result.categories["docs"].score <= 40
    assert [g["id"] for g in result.categories["docs"].gates] == ["gate.docs.no_readme"]
    assert any(r["rule_id"] == "docs.readme_missing" for r in result.recommendations)


def test_license_is_optional_for_private_repo_and_not_a_hard_limit_for_public_repo():
    public = healthy()
    public.files.license_present = False
    public.files.license_spdx = None
    public_result = score(public)
    assert public_result.raw["docs.license"] == 0
    assert not public_result.categories["docs"].gates
    assert any(r["rule_id"] == "docs.no_license" for r in public_result.recommendations)

    private = healthy()
    private.meta.visibility = "private"
    private.files.license_present = False
    private.files.license_spdx = None
    private_result = score(private)
    assert private_result.raw["docs.license"] is None
    assert private_result.categories["docs"].status == "ok"
    assert all(r["rule_id"] != "docs.no_license" for r in private_result.recommendations)


def test_truncated_file_inventory_does_not_turn_unknown_files_into_defects():
    snap = healthy()
    snap.files = FilesStats(inventory_complete=False, dependency_manifests=["pyproject.toml"],
                            lockfile_required_manifests=["pyproject.toml"], unlocked_manifests=["pyproject.toml"])
    snap.coverage["files"] = Coverage(status=SourceStatus.PARTIAL, completeness=0.7)
    raw, _ = compute_raw(snap, now=NOW)
    assert raw["code.lockfile"] is None and raw["code.linter_count"] is None
    assert raw["docs.readme_quality"] is None and raw["docs.license"] is None
    assert raw["docs.practices"] is None and raw["docs.sourcecraft_policies"] is None
    result = score(snap)
    assert all(rec["rule_id"] not in {"code.lockfile", "code.tooling", "docs.readme", "docs.readme_sections"}
               for rec in result.recommendations)


def test_truncated_code_does_not_prove_missing_tests_or_sample_ratios():
    snap = healthy()
    snap.code.truncated = True
    snap.code.test_files = 0
    snap.code.test_lines = 0
    snap.tree.test_paths = 0
    snap.coverage["code"] = Coverage(status=SourceStatus.PARTIAL, completeness=0.25)
    raw, _ = compute_raw(snap, now=NOW)
    assert "code.tests_ratio" not in raw
    assert "code.todo_density" not in raw
    assert "code.heavy_files_share" not in raw
    assert all(rec["rule_id"] != "code.no_tests" for rec in score(snap).recommendations)

    snap.code.test_files = 2
    assert compute_raw(snap, now=NOW)[0]["code.tests_ratio"] == 0.0001


def test_truncated_issues_and_pulls_do_not_report_biased_ratios():
    snap = healthy()
    snap.coverage["issues"] = Coverage(status=SourceStatus.PARTIAL, completeness=0.5)
    snap.coverage["pulls"] = Coverage(status=SourceStatus.PARTIAL, completeness=0.5)
    raw, _ = compute_raw(snap, now=NOW)
    assert not any(key.startswith("issues.") for key in raw)
    assert "activity.merged_prs_90d" not in raw
    assert "activity.pr_authors_365d" not in raw


def test_release_recommendation_requires_confirmed_absence():
    snap = healthy()
    snap.releases = ReleasesStats()
    snap.coverage["releases"] = Coverage(status=SourceStatus.UNAVAILABLE)
    assert all(rec["rule_id"] != "activity.no_releases" for rec in score(snap).recommendations)
    snap.coverage["releases"] = na("нет релизов и тегов")
    assert any(rec["rule_id"] == "activity.no_releases" for rec in score(snap).recommendations)


def test_dead_project_activity_capped():
    snap = healthy()
    snap.git.last_commit_at = NOW - timedelta(days=500)
    snap.git.commits_90d = snap.git.meaningful_commits_90d = 0
    r = score(snap)
    assert r.categories["activity"].score <= 20
    assert score(healthy()).total - r.total >= 8


def test_repository_update_timestamp_is_not_a_commit():
    snap = healthy()
    snap.git = None
    snap.meta.last_updated = NOW - timedelta(days=600)
    snap.coverage["git"] = na("история коммитов не получена")
    result = score(snap)
    assert "activity.days_since_last_commit" not in result.raw
    assert all(g["id"] != "gate.activity.dead_year" for g in result.categories["activity"].gates)
    assert all(r["rule_id"] != "activity.dead" for r in result.recommendations)


def test_stale_issues_lower_issues_category():
    snap = healthy()
    for i in snap.issues.items:
        if i.status_type == "initial":
            i.updated_at = NOW - timedelta(days=120)
            i.first_response_hours = None
            i.created_at = NOW - timedelta(days=200)
    r = score(snap)
    assert r.categories["issues"].score < score(healthy()).categories["issues"].score - 20


def test_unanswered_issue_uses_actual_elapsed_wait_not_fixed_proxy():
    snap = healthy()
    pending = next(issue for issue in snap.issues.items if issue.status_type == "initial")
    pending.created_at = NOW - timedelta(days=8)
    pending.first_response_hours = None
    for issue in snap.issues.items:
        if issue is not pending:
            issue.comments = None
    raw, _ = compute_raw(snap, now=NOW)
    assert raw["issues.first_response_median_h"] == 192.0


def test_empty_commit_spam_does_not_raise_activity():
    snap = healthy()
    snap.git.commits_90d = 600
    snap.git.commits_365d = 850
    snap.git.empty_commits_365d = 500
    snap.git.burst_commits_365d = 500
    snap.git.activity_authenticity = 0.3
    r = score(snap)
    assert "artificial_activity" in r.flags
    assert r.categories["activity"].score < score(healthy()).categories["activity"].score


def test_missing_security_data_is_not_penalized():
    snap = healthy()
    snap.security = None
    snap.coverage["security"] = na("сканирование выключено")
    r = score(snap)
    assert r.categories["security"].status == "no_data"
    assert r.confidence == 0.82
    assert r.total >= score(healthy()).total - 3  # без данных не хуже, чем с хорошими данными (в пределах округления)


def test_security_source_outage_has_correct_reason():
    snap = healthy()
    snap.security = None
    snap.coverage["security"] = Coverage(status=SourceStatus.UNAVAILABLE, error="timeout")
    result = score(snap)
    assert result.categories["security"].status == "no_data"
    assert result.categories["security"].reason == "источник временно недоступен: timeout"
    assert result.confidence == 0.82


def test_clean_security_scan_counts_as_positive_signal():
    snap = healthy()
    snap.security = SecurityStats(source="sarif", findings=[], scanning_enabled=True, last_scan_at=NOW)
    r = score(snap)
    assert r.categories["security"].status == "ok"
    assert r.categories["security"].score == 100
    assert r.confidence == 1.0


def test_undated_or_stale_import_cannot_prove_clean_security_or_current_findings():
    for scan_at in (None, NOW - timedelta(days=91), NOW + timedelta(days=2)):
        snap = healthy()
        snap.security = SecurityStats(source="sarif", findings=[], scanning_enabled=True, last_scan_at=scan_at)
        result = score(snap)
        assert result.categories["security"].status == "no_data"
        assert result.raw["security.scan_unverified"] is True
        assert result.confidence == 0.82

        snap.security.findings = [SecurityFinding(severity="critical", kind="sca", status="open")]
        result = score(snap)
        assert result.categories["security"].status == "no_data"
        assert not result.categories["security"].gates


def test_current_head_appsec_finding_counts_even_without_scan_date():
    snap = healthy()
    snap.security = SecurityStats(source="sourcecraft_appsec", findings=[
        SecurityFinding(severity="critical", kind="sca", status="open")
    ], scanning_enabled=True)
    result = score(snap)
    assert result.categories["security"].status == "ok"
    assert result.categories["security"].score <= 25


def test_old_ci_runs_do_not_limit_current_ci():
    snap = healthy()
    for run in snap.ci.runs:
        run.status = "failed"
        run.created_at = NOW - timedelta(days=120)
    result = score(snap)
    assert result.raw["ci.run_history_stale"] is True
    assert "ci.last5_all_failed" not in result.raw
    assert all(g["id"] != "gate.ci.five_failures" for g in result.categories["ci"].gates)
    assert all(r["rule_id"] != "ci.failing" for r in result.recommendations)


def test_zero_issues_is_no_data_not_bad():
    snap = healthy()
    snap.issues = None
    snap.coverage["issues"] = na("нет issues")
    r = score(snap)
    assert r.categories["issues"].status == "no_data" and r.total >= score(healthy()).total - 3


def test_minor_signal_cannot_swing_total():
    snap = healthy()
    snap.code.large_files = 5
    snap.code.binary_files = 80  # доля тяжёлых файлов растёт
    r = score(snap)
    assert abs(score(healthy()).total - r.total) <= 2


def test_deterministic():
    a, b = score(healthy()), score(healthy())
    assert a.total == b.total and a.as_row()["categories"] == b.as_row()["categories"]


def test_malformed_numeric_metric_is_treated_as_no_data():
    r = score_snapshot(healthy(), overrides={"ci.success_rate": "not-a-number"}, now=NOW, with_recommendations=False)
    metric = next(m for m in r.categories["ci"].metrics if m.id == "ci.success_rate")
    assert metric.norm is None
    assert r.total is not None
    assert r.categories["ci"].status == "ok"


def test_malformed_bool_metric_is_treated_as_no_data():
    r = score_snapshot(healthy(), overrides={"docs.description": "unknown"}, now=NOW, with_recommendations=False)
    metric = next(m for m in r.categories["docs"].metrics if m.id == "docs.description")
    assert metric.norm is None
    assert r.total is not None


def test_methodology_condition_evaluator_rejects_python_execution():
    assert _eval("raw.get('docs.license') == 0", {"docs.license": 0}, {}, {})
    assert not _eval("__import__('os').system('echo nope')", {}, {}, {})


def test_partial_large_repo_marks_low_coverage_categories():
    snap = healthy()
    snap.code = None
    snap.coverage["code"] = Coverage(status=SourceStatus.UNAVAILABLE, error="timeout")
    r = score(snap)
    assert r.categories["code_health"].status == "no_data"
    assert "code_health" in [n["category"] for n in r.no_data]


def test_empty_repository_has_no_score():
    snap = healthy()
    snap.meta.is_empty = True
    r = score(snap)
    assert r.total is None and "empty_repository" in r.flags


def test_ci_access_restricted_uses_pr_workflows():
    snap = healthy()
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = [{"pr": str(i), "status": "success", "disabled": False, "created_at": (NOW - timedelta(days=i)).isoformat()} for i in range(10)]
    snap.coverage["ci"] = Coverage(status=SourceStatus.ACCESS_RESTRICTED)
    r = score(snap)
    assert r.categories["ci"].status == "ok" and r.categories["ci"].score >= 70


def test_confirmed_absence_of_ci_config_is_scored_without_inventing_run_metrics():
    snap = healthy()
    snap.files.ci_config = False
    snap.ci.config_present = False
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = []
    snap.coverage["ci"] = Coverage(status=SourceStatus.ACCESS_RESTRICTED)
    result = score(snap)
    assert result.categories["ci"].status == "ok"
    assert result.categories["ci"].score == 0
    assert result.categories["ci"].coverage < 0.5
    assert result.confidence == 1.0
    assert "ci_access_restricted" not in result.flags
    assert next(m for m in result.categories["ci"].metrics if m.id == "ci.success_rate").norm is None


def test_missing_ci_config_is_not_proof_when_file_inventory_failed():
    snap = healthy()
    snap.files.ci_config = False
    snap.ci.config_present = False
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = []
    snap.coverage["files"] = Coverage(status=SourceStatus.UNAVAILABLE)
    snap.coverage["ci"] = Coverage(status=SourceStatus.ACCESS_RESTRICTED)
    result = score(snap)
    assert result.categories["ci"].status == "no_data"
    assert result.confidence == 0.70  # CI и документация без подтверждённого файла не участвуют


def test_truncated_tree_cannot_prove_absence_of_ci():
    snap = healthy()
    snap.files.ci_config = False
    snap.ci.config_present = False
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = []
    snap.coverage["tree"] = Coverage(status=SourceStatus.PARTIAL)
    result = score(snap)
    assert result.categories["ci"].status == "no_data"
