"""Counterexamples about what the score may claim, beyond formula regressions."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from repohealth.collectors.code import collect_code
from repohealth.collectors.files import _parse_ci_config, _readme_features
from repohealth.collectors.test_signals import has_test_definition
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import Coverage, SecurityFinding, SourceStatus
from tests.scenarios.test_evidence_methodology import complete


@pytest.mark.parametrize("kind", ["sca", "sast", "dast"])
def test_high_finding_cannot_look_green_or_pass_security_ok_filter(kind):
    snap = complete()
    snap.security.findings = [SecurityFinding(kind=kind, severity="high")]
    result = score_snapshot(snap)
    assert result.total <= 69
    assert result.categories["security"].score < 60
    assert "high_risk" in result.flags
    assert "critical_risk" not in result.flags


@pytest.mark.parametrize("kind,severity", [("sca", "high"), ("sca", "critical"), ("secret", "high")])
@pytest.mark.parametrize("partial", [False, True])
def test_unknown_security_interval_contains_later_observed_risky_score(kind, severity, partial):
    snap = complete()
    snap.security.findings = [SecurityFinding(kind=kind, severity=severity)]
    known = score_snapshot(snap)
    snap.security.findings = []
    snap.coverage["security"] = Coverage(status=SourceStatus.PARTIAL if partial else SourceStatus.UNAVAILABLE)
    unknown = score_snapshot(snap)
    assert unknown.total is None
    assert unknown.assessment["lower"] <= known.total <= unknown.assessment["upper"]
    assert unknown.assessment["risk_status_unknown"]
    forged = score_snapshot(snap, overrides={"security.findings_complete": True})
    assert forged.assessment == unknown.assessment


def test_bad_classification_does_not_silently_become_low_risk():
    snap = complete()
    snap.security.findings = [SecurityFinding(kind="other", severity="unknown")]
    result = score_snapshot(snap)
    assert result.raw["security.open_weighted"] is None
    assert result.total is None


def test_failed_prs_do_not_assert_a_broken_default_branch():
    snap = complete()
    for run in snap.ci.runs:
        run.event_type, run.status = "pr_update", "failed"
    result = score_snapshot(snap)
    assert result.raw["ci.success_rate"] == 0
    assert not result.categories["ci"].gates
    assert not result.assessment["risks"]
    rec = next(r for r in result.recommendations if r["rule_id"] == "ci.failing")
    assert "ветк" in rec["action"]


@pytest.mark.parametrize("text", ["", "# CI", "[]", "true", "workflows: []", "workflows: {test: {tasks: []}}", "[broken"])
def test_placeholder_ci_is_not_configured(text):
    cfg = _parse_ci_config(text)
    assert cfg["invalid"]


def test_pr_trigger_must_reference_an_existing_workflow():
    cfg = _parse_ci_config('"on": {pull_request: missing, push: build}\nworkflows: {build: {tasks: [check]}}')
    assert cfg["triggers"] == ["push"]


def test_old_pr_runs_do_not_reactivate_deleted_config():
    snap = complete()
    snap.files.ci_config = snap.files.ci_config_valid = False
    for run in snap.ci.runs:
        run.event_type = "pr_update"
        run.created_at = snap.collected_at - timedelta(days=100)
    result = score_snapshot(snap)
    assert result.raw["ci.config_present"] is False
    assert result.raw["ci.pr_trigger"] is False


@pytest.mark.parametrize("text,language,expected", [
    ('# def test_fake(): pass', 'Python', False),
    ('"def test_fake(): pass"', 'Python', False),
    ('def helper(): return 1', 'Python', False),
    ('def test_real(): assert 1 == 1', 'Python', True),
    ('def test_incomplete(', 'Python', None),
    ('// test("fake", () => {})', 'JavaScript', False),
    ('const text = \'test("fake", () => {})\';', 'JavaScript', False),
    ('test("sum", () => expect(sum(1, 1)).toBe(2));', 'TypeScript', True),
    ('/* @Test */ class Helper {}', 'Java', False),
    ('@Test void adds() {}', 'Java', True),
    ('func TestSum(t *testing.T) {}', 'Go', True),
    ('#[test]\nfn adds() {}', 'Rust', True),
    ('test unsupported_format', 'Haskell', None),
])
def test_static_test_declarations_exclude_comments_strings_and_helpers(text, language, expected):
    assert has_test_definition(text, language) is expected


def test_comment_only_test_file_does_not_change_score(monkeypatch):
    from repohealth.config import Settings
    contents = [SimpleNamespace(path="app.py", data=b"def add(a, b): return a+b")]
    monkeypatch.setattr("repohealth.collectors.code.gitmod.iter_archive", lambda *a, **kw: iter(contents))
    ctx = SimpleNamespace(clone_path="unused", settings=Settings(_env_file=None), url=lambda: "https://example.invalid")
    snap = complete()
    snap.code = collect_code(ctx).data
    before = score_snapshot(snap)
    contents.append(SimpleNamespace(path="tests/test_app.py", data=b"# tests will be here"))
    snap.code = collect_code(ctx).data
    after = score_snapshot(snap)
    assert before.total == after.total
    assert after.raw["code.tests_ratio"] is False
    contents[-1].data = b"def test_add(): assert 1+1 == 2"
    snap.code = collect_code(ctx).data
    assert score_snapshot(snap).total > after.total


def test_unsupported_language_is_unknown_not_no_tests(monkeypatch):
    from repohealth.config import Settings
    monkeypatch.setattr("repohealth.collectors.code.gitmod.iter_archive", lambda *a, **kw: iter([
        SimpleNamespace(path="test/spec.hs", data=b"main = runTests")]))
    snap = complete()
    snap.code = collect_code(SimpleNamespace(clone_path="unused", settings=Settings(_env_file=None),
                                            url=lambda: "https://example.invalid")).data
    assert score_snapshot(snap).raw["code.tests_ratio"] is None


def test_usage_is_not_also_a_project_description_and_fences_are_not_headings():
    snap = complete()
    snap.files.readme = _readme_features("## Usage\nparse(data)\n")
    assert score_snapshot(snap).raw["docs.readme_quality"] == .5
    snap.files.readme = _readme_features("# Parser\nParses data.\n```md\n## Usage\nparse(data)\n## Install\npip install parser\n```\n")
    assert score_snapshot(snap).raw["docs.readme_quality"] == .5
    rst = _readme_features("Parser\n======\nParses data.\nUsage\n-----\nparse(data)\nInstall\n-------\npip install parser\n")
    assert set(rst.content_sections) >= {"description", "usage", "install"}


def test_previous_detection_does_not_claim_new_test_or_readme_checks():
    snap = complete()
    snap.code.test_definition_files = None
    snap.files.readme.content_detection_version = 0
    snap.files.ci_config_valid = None
    result = score_snapshot(snap)
    for key in ("code.tests_ratio", "docs.readme_quality", "ci.config_present"):
        assert result.raw[key] is None


def test_unknown_security_lower_bound_accounts_for_category_cap_with_weak_other_categories():
    snap = complete()
    snap.security.findings = [SecurityFinding(kind="secret", severity="high")]
    zeros = {key: 0 for key in score_snapshot(snap).raw if key in {
        "code.tests_ratio", "code.lockfile", "code.quality_tooling", "docs.readme_quality", "docs.license",
        "docs.practices", "docs.description", "ci.config_present", "ci.success_rate", "ci.pr_trigger",
        "issues.triage_usage", "issues.response_within_7d"}}
    known = score_snapshot(snap, overrides=zeros)
    snap.security.findings = []
    snap.coverage["security"] = Coverage(status=SourceStatus.PARTIAL)
    unknown = score_snapshot(snap, overrides=zeros)
    assert unknown.assessment["lower"] <= known.assessment["lower"] <= unknown.assessment["upper"]
