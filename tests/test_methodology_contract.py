"""Adversarial contracts across collectors, persisted evidence and ranking inputs."""
import itertools
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from repohealth.collectors.gitstats import collect_git
from repohealth.collectors.security import collect_security
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import Coverage, SecurityFinding, SourceStatus
from tests.scenarios.factory import NOW
from tests.scenarios.test_evidence_methodology import complete
from tests.test_gitlog import _git
from tests.test_security_collector import SCAN_TIME, _appsec_ctx, _ctx, _fake_appsec


def test_verified_appsec_result_reaches_score_and_ranking_eligibility(monkeypatch):
    _fake_appsec(monkeypatch)
    result = collect_security(_appsec_ctx())
    snap = complete()
    snap.collected_at = datetime.fromtimestamp(SCAN_TIME / 1000, UTC)
    snap.meta.head_sha = "current-sha"
    snap.security = result.data
    snap.coverage["security"] = result.coverage()
    score = score_snapshot(snap)
    assert score.categories["security"].score == 100
    assert score.total is not None
    assert score.assessment["eligible"]
    assert score.raw["security.resolved_ratio_90d"] is None


@pytest.mark.parametrize("source", ["sarif", "sourcecraft_appsec", "upload"])
def test_self_report_cannot_impersonate_verified_scan(source):
    result = collect_security(_ctx({"source": source, "last_scan_at": NOW.isoformat(), "findings": [],
                                   "verified_commit_sha": "fixture-head", "open_findings_complete": True}))
    snap = complete()
    snap.security = result.data
    snap.coverage["security"] = result.coverage()
    score = score_snapshot(snap)
    assert score.total is None
    assert score.categories["security"].coverage == 0
    assert not score.assessment["risks"]


def test_whatif_cannot_fabricate_security_provenance():
    snap = complete()
    snap.security.verified_commit_sha = None
    result = score_snapshot(snap, overrides={"security.verified_current_scan": True,
                            "security.open_weighted": 0, "security.scan_fresh": True})
    assert result.total is None and result.categories["security"].coverage == 0


@pytest.mark.parametrize("mutation", ["different_head", "missing_head", "old", "future", "unverified", "incomplete"])
def test_security_provenance_and_time_are_mandatory(mutation):
    snap = complete()
    if mutation == "different_head":
        snap.meta.head_sha = "new-head"
    elif mutation == "missing_head":
        snap.security.verified_commit_sha = None
    elif mutation == "old":
        snap.security.last_scan_at = NOW - timedelta(days=91)
    elif mutation == "future":
        snap.security.last_scan_at = NOW + timedelta(minutes=1)
    elif mutation == "unverified":
        snap.security.current_head_unverified = True
    else:
        snap.security.open_findings_complete = False
    assert score_snapshot(snap).total is None


def test_unknown_finding_type_is_not_a_clean_scan(monkeypatch):
    _fake_appsec(monkeypatch, groups=[{"uuid": "x", "filter_severity": "UNRECOGNISED"}])
    result = collect_security(_appsec_ctx())
    assert not result.data.open_findings_complete
    assert not result.data.scanning_enabled


def test_empty_commit_cannot_refresh_activity(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.invalid")
    _git(repo, "config", "user.name", "Dev")
    (repo / "source.py").write_text("print(1)\n")
    _git(repo, "add", ".")
    past = (datetime.now(UTC) - timedelta(days=200)).isoformat()
    _git(repo, "commit", "-qm", "fix", env={**os.environ, "GIT_AUTHOR_DATE": past, "GIT_COMMITTER_DATE": past})
    ctx = SimpleNamespace(clone_path=repo, settings=SimpleNamespace(history_window_days=730), extra={},
                          meta=SimpleNamespace(default_branch="main"), url=lambda path="": "https://example.invalid" + path)
    before = collect_git(ctx)
    _git(repo, "commit", "--allow-empty", "-qm", "Improve repository health")
    after = collect_git(ctx)
    assert after.data.last_commit_at > before.data.last_commit_at
    assert after.data.last_change_at == before.data.last_change_at
    snap = complete()
    snap.collected_at = datetime.now(UTC)
    snap.git = before.data
    old = score_snapshot(snap).categories["activity"].score
    snap.git = after.data
    assert score_snapshot(snap).categories["activity"].score == old


def test_conflicting_run_duplicates_are_order_independent():
    snap = complete()
    conflict = snap.ci.runs[-1].model_copy(update={"status": "failed"})
    snap.ci.runs.append(conflict)
    a = score_snapshot(snap)
    snap.ci.runs.reverse()
    b = score_snapshot(snap)
    assert a.raw["ci.sample_size"] == b.raw["ci.sample_size"] == 19
    assert a.assessment == b.assessment


def test_future_completion_cannot_be_used_as_observed_success():
    snap = complete()
    for run in snap.ci.runs:
        run.finished_at = NOW + timedelta(days=2)
    assert score_snapshot(snap).raw["ci.success_rate"] is None


@pytest.mark.parametrize("kind", ["duplicate", "unknown_status", "future_issue", "future_response"])
def test_unreliable_issue_cohort_stays_unknown(kind):
    snap = complete()
    if kind == "duplicate":
        snap.issues.items.append(snap.issues.items[0].model_copy())
    elif kind == "unknown_status":
        snap.issues.items[0].status_type = "unknown"
    elif kind == "future_issue":
        snap.issues.items[0].created_at = NOW + timedelta(days=10)
    else:
        snap.issues.items[0].first_response_hours = 10000
    assert score_snapshot(snap).raw["issues.response_within_7d"] is None


@pytest.mark.parametrize("critical", [False, True])
def test_all_source_mask_combinations_cannot_create_a_better_rank(critical):
    source_groups = [("security",), ("code",), ("files", "tree"), ("git",), ("ci",), ("issues",)]
    original = complete()
    if critical:
        original.security.findings.append(SecurityFinding(kind="sast", severity="critical", status="open"))
    base = score_snapshot(original, with_recommendations=False)
    for mask in itertools.product((False, True), repeat=len(source_groups)):
        snap = original.model_copy(deep=True)
        for hidden, sources in zip(mask, source_groups, strict=True):
            if hidden:
                for source in sources:
                    snap.coverage[source] = Coverage(status=SourceStatus.UNAVAILABLE)
        score = score_snapshot(snap, with_recommendations=False)
        assert 0 <= score.assessment["lower"] <= score.assessment["upper"] <= 100
        assert 0 <= score.confidence <= 1
        if score.total is not None:
            assert score.total <= base.total, mask
            assert score.confidence <= base.confidence
        if not critical:
            assert score.assessment["lower"] <= base.assessment["lower"]
            assert score.assessment["upper"] >= base.assessment["upper"]


def test_empty_readme_headings_do_not_confirm_instructions():
    from repohealth.collectors.files import _readme_features
    snap = complete()
    snap.files.readme = _readme_features("# Name\n## Installation\n## Usage\n## Run\n" * 10)
    score = score_snapshot(snap)
    assert score.raw["docs.readme_quality"] == .25  # presence only
    snap.files.readme = _readme_features("# Name\nA parser.\n## Installation\npip install parser\n## Usage\nparse(data)\n")
    assert score_snapshot(snap).raw["docs.readme_quality"] == 1


def test_empty_test_files_and_tree_names_do_not_prove_test_contents():
    snap = complete()
    snap.code.nonempty_test_files = 0
    assert score_snapshot(snap).raw["code.tests_ratio"] is False
    snap.code.test_content_checked = False
    assert score_snapshot(snap).raw["code.tests_ratio"] is None


def test_old_readme_detector_is_not_silently_upgraded_to_content_validation():
    snap = complete()
    snap.files.readme.content_sections = None
    assert score_snapshot(snap).raw["docs.readme_quality"] is None


def test_unknown_appsec_engine_cannot_bypass_secret_risk_cap(monkeypatch):
    _fake_appsec(monkeypatch, groups=[{"uuid": "unclassified", "filter_severity": "HIGH", "filter_type": "UNKNOWN"}])
    result = collect_security(_appsec_ctx())
    assert not result.data.open_findings_complete
    assert "неизвестным типом" in result.note


def test_skipped_large_file_cannot_prove_absent_tests(monkeypatch):
    from repohealth.collectors.code import collect_code
    monkeypatch.setattr("repohealth.collectors.code.gitmod.iter_archive", lambda *args, **kwargs: iter([
        SimpleNamespace(path="app.py", data=b"print(1)"), SimpleNamespace(path="tests/test_app.py", data=None),
    ]))
    result = collect_code(SimpleNamespace(clone_path="unused", settings=SimpleNamespace(cap_code_file_bytes=10, cap_code_files=100),
                                         url=lambda: "https://example.invalid"))
    snap = complete()
    snap.code = result.data
    snap.coverage["code"] = result.coverage()
    assert result.status == SourceStatus.PARTIAL
    assert score_snapshot(snap).raw["code.tests_ratio"] is None


def test_branch_move_during_collection_keeps_tree_code_and_scan_on_same_sha(monkeypatch, tmp_path):
    from repohealth import pipeline
    from repohealth.collectors.base import CollectorResult
    from repohealth.config import Settings
    from repohealth.snapshot.models import TreeStats
    snap = complete()
    snap.meta.head_sha = "before-clone"
    revisions = []

    def tree(ctx):
        revisions.append(ctx.meta.head_sha)
        return CollectorResult("tree", SourceStatus.OK, TreeStats(files=len(revisions)))

    for name in ("issues", "pulls", "releases", "files", "ci", "git", "code", "security"):
        monkeypatch.setattr(pipeline, "collect_" + name, lambda _ctx: CollectorResult("unused", SourceStatus.UNAVAILABLE))
    monkeypatch.setattr(pipeline, "collect_tree", tree)
    monkeypatch.setattr(pipeline.gitmod, "clone_bare", lambda *args, **kwargs: SimpleNamespace(
        path=tmp_path, shallow=False, seconds=0, size_bytes=0, head_sha="after-clone"))
    monkeypatch.setattr(pipeline.gitmod, "cleanup", lambda path: None)
    result = pipeline.build_snapshot(SimpleNamespace(), snap.meta, "full", Settings(_env_file=None))
    assert revisions == ["before-clone", "after-clone"]
    assert result.meta.head_sha == "after-clone" and result.tree.files == 2
