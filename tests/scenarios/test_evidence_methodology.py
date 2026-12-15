"""v2 acceptance properties; v1.6 is frozen separately for reproducible comparisons."""
from datetime import timedelta

import pytest

from repohealth.methodology.engine import comparable_score_delta, load_methodology, score_snapshot
from repohealth.snapshot.models import Coverage, IssuesStats, SecurityFinding, SourceStatus
from repohealth.views import view_from_score
from tests.scenarios.factory import NOW, healthy


def complete():
    snap = healthy()
    snap.security.source = "sourcecraft_appsec"
    for issue in snap.issues.items:
        issue.comments_complete = issue.response_checked = True
    # Five open issues, so every scored proportion meets the declared floor.
    for i in range(2):
        issue = snap.issues.items[-1].model_copy(deep=True)
        issue.slug = f"extra-{i}"
        snap.issues.items.append(issue)
    snap.issues.total_seen = len(snap.issues.items)
    snap.issues.open = 5
    return snap


def test_complete_profile_is_high_and_interval_collapses():
    result = score_snapshot(complete())
    assert result.methodology_version == "2.2"
    assert result.total >= 95
    assert result.confidence == 1
    assert result.assessment["lower"] == result.assessment["upper"]
    assert not result.flags


@pytest.mark.parametrize("mid", [m["id"] for m in load_methodology()["metrics"]])
def test_masking_one_observation_never_improves_confirmed_minimum(mid):
    snap = complete()
    base = score_snapshot(snap, with_recommendations=False)
    hidden = score_snapshot(snap, overrides={mid: None}, with_recommendations=False)
    assert hidden.assessment["lower"] <= base.assessment["lower"]
    assert hidden.assessment["upper"] >= base.assessment["upper"]
    assert hidden.confidence < base.confidence
    assert comparable_score_delta(base, hidden) is None


def test_readme_alone_cannot_enter_ranking_and_requests_evidence():
    snap = complete()
    for source in snap.coverage:
        if source not in {"files", "tree"}:
            snap.coverage[source] = Coverage(status=SourceStatus.UNAVAILABLE)
            setattr(snap, source, None)
    result = score_snapshot(snap)
    assert result.total is None
    assert result.assessment["lower"] < 45
    assert result.assessment["upper"] > 90
    assert any(r["rule_id"] == "evidence.security" for r in result.recommendations)
    assert all(r["expected_delta"] is None for r in result.recommendations if r["rule_id"].startswith("evidence."))


@pytest.mark.parametrize("kind,severity,cap", [("sca", "critical", 39), ("secret", "high", 29)])
def test_critical_risk_cannot_be_compensated_by_other_categories(kind, severity, cap):
    snap = complete()
    snap.security.findings.append(SecurityFinding(kind=kind, severity=severity, status="open"))
    result = score_snapshot(snap)
    assert result.total <= cap and result.assessment["upper"] <= cap
    assert "critical_risk" in result.flags
    snap.coverage["security"] = Coverage(status=SourceStatus.ACCESS_RESTRICTED)
    assert score_snapshot(snap).total is None  # hiding the gate cannot win a rank


def test_todo_deletion_test_padding_author_and_commit_inflation_do_not_buy_points():
    snap = complete()
    before = score_snapshot(snap)
    snap.code.todo_total = snap.code.todo_old_180d = 0
    snap.code.test_lines *= 50
    snap.code.large_files = 0
    snap.git.human_authors_365d = snap.git.bus_factor_365d = 100
    snap.git.meaningful_commits_90d = 10000
    after = score_snapshot(snap)
    assert before.total == after.total


def test_solo_project_gets_same_practice_score_as_team():
    snap = complete()
    team = score_snapshot(snap)
    snap.git.human_authors_365d = snap.git.bus_factor_365d = 1
    solo = score_snapshot(snap)
    assert solo.total == team.total
    assert solo.assessment["context"]["contributors"] == "solo"


@pytest.mark.parametrize("count", [0, 1, 4, 5])
def test_ci_minimum_sample_size_and_pr_runs(count):
    snap = complete()
    snap.ci.runs = snap.ci.runs[:count]
    for run in snap.ci.runs:
        run.event_type = "pr_update"
    result = score_snapshot(snap)
    assert result.raw["ci.sample_size"] == count
    assert (result.raw["ci.success_rate"] is not None) == (count >= 5)
    if count < 5:
        assert result.categories["ci"].lower < result.categories["ci"].upper


def test_ci_duplicates_merge_checks_and_stale_runs_do_not_inflate_sample():
    snap = complete()
    snap.ci.runs = [snap.ci.runs[0]] * 20
    snap.ci.pr_workflow_statuses = [{"status": "success", "created_at": NOW.isoformat()}] * 30
    assert score_snapshot(snap).raw["ci.sample_size"] == 1
    snap.ci.runs[0].created_at = NOW - timedelta(days=100)
    r = score_snapshot(snap)
    assert r.raw["ci.sample_size"] == 0
    assert not r.raw["ci.last5_all_failed"]


def test_comments_missing_is_unknown_but_confirmed_unanswered_is_failed_deadline():
    snap = complete()
    cohort = snap.issues.items[:8]
    for issue in cohort:
        issue.first_response_hours = None
        issue.comments = 0
    unanswered = score_snapshot(snap)
    assert unanswered.raw["issues.response_within_7d"] == 0
    cohort[0].comments_complete = False
    unknown = score_snapshot(snap)
    assert unknown.raw["issues.response_within_7d"] is None
    assert unknown.assessment["lower"] == unanswered.assessment["lower"]
    assert unknown.assessment["upper"] > unanswered.assessment["upper"]


def test_old_snapshots_do_not_claim_verified_human_response():
    assert score_snapshot(healthy()).raw["issues.response_within_7d"] is None


def test_partial_security_cannot_prove_clean_but_preserves_observed_risk():
    snap = complete()
    snap.coverage["security"] = Coverage(status=SourceStatus.PARTIAL, completeness=0.5)
    snap.security.findings.append(SecurityFinding(kind="sca", severity="critical", status="open"))
    result = score_snapshot(snap)
    assert result.raw["security.open_weighted"] is None
    assert result.total is None
    assert result.assessment["upper"] <= 39
    assert any(r["rule_id"] == "sec.critical_open" for r in result.recommendations)


def test_young_issues_do_not_count_as_slow_responses():
    snap = complete()
    for issue in snap.issues.items:
        issue.created_at = NOW - timedelta(days=2)
        issue.first_response_hours = None
    assert score_snapshot(snap).raw["issues.response_sample_size"] == 0


def test_absent_issues_are_not_applicable_but_api_failure_stays_unknown():
    snap = complete()
    snap.issues = IssuesStats()
    snap.coverage["issues"] = Coverage(status=SourceStatus.NOT_APPLICABLE)
    na = score_snapshot(snap)
    assert na.categories["issues"].status == "not_applicable"
    assert na.assessment["applicable_weight"] == 90
    snap.coverage["issues"] = Coverage(status=SourceStatus.UNAVAILABLE)
    unknown = score_snapshot(snap)
    assert unknown.categories["issues"].status == "no_data"
    assert unknown.assessment["applicable_weight"] == 100


def test_license_and_lockfile_have_explicit_applicability():
    snap = complete()
    snap.meta.visibility = "private"
    snap.files.lockfile_required_manifests = []
    result = score_snapshot(snap)
    metrics = {m.id:m for c in result.categories.values() for m in c.metrics}
    assert metrics["docs.license"].state == metrics["code.lockfile"].state == "not_applicable"
    assert result.confidence == 1


def test_empty_has_no_bounds_rank_or_recommendations():
    snap = complete()
    snap.meta.is_empty = True
    result = score_snapshot(snap)
    assert result.total is result.assessment["lower"] is result.assessment["upper"] is None
    assert not result.recommendations


def test_view_contains_range_and_traceable_new_metric():
    snap = complete()
    view = view_from_score(snap, score_snapshot(snap))
    assert view["score"]["assessment"]["eligible"]
    facts = {f["key"] for f in view["snapshot"]["facts"]}
    response = next(m for c in view["categories"] for m in c["metrics"] if m["id"] == "issues.response_within_7d")
    assert any(key in facts for key in response["evidence"])


def test_deterministic_snapshot_and_versioned_legacy_replay():
    snap = complete()
    from repohealth.methodology.engine import METHODOLOGY_PATH
    legacy = load_methodology(str(METHODOLOGY_PATH.with_name("legacy-1.6.yaml")))
    before = snap.content_hash()
    a, b = score_snapshot(snap), score_snapshot(snap)
    assert a.assessment == b.assessment and a.total == b.total
    assert score_snapshot(snap, methodology=legacy).methodology_version == "1.6"
    assert before == snap.content_hash()
