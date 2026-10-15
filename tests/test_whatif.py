"""What-if: ожидаемый эффект рекомендации — это честный пересчёт методики."""
from datetime import timedelta

from repohealth.methodology.engine import comparable_score_delta, score_snapshot
from repohealth.recommend.engine import known_rule_ids, overrides_for_rules
from repohealth.snapshot.models import SecurityFinding, SecurityStats
from tests.scenarios.factory import NOW
from tests.scenarios.test_evidence_methodology import complete as healthy


def test_expected_delta_matches_recomputation():
    snap = healthy()
    snap.files.license_present, snap.files.license_spdx = False, None
    base = score_snapshot(snap, now=NOW)
    rec = next(r for r in base.recommendations if r["rule_id"] == "docs.no_license")
    simulated = score_snapshot(snap, overrides=overrides_for_rules(["docs.no_license"]), now=NOW, with_recommendations=False)
    assert rec["expected_delta"] == round(simulated.total - base.total, 1) > 0


def test_multiple_rules_combine():
    snap = healthy()
    snap.files.license_present, snap.files.license_spdx = False, None
    snap.files.readme.sections, snap.files.readme.length = [], 50
    base = score_snapshot(snap, now=NOW)
    both = score_snapshot(snap, overrides=overrides_for_rules(["docs.no_license", "docs.readme_missing"]), now=NOW, with_recommendations=False)
    assert both.total > base.total


def test_appsec_whatif_updates_weighted_and_severity_counts_together():
    snap = healthy()
    snap.security = SecurityStats(source="upload", last_scan_at=NOW, findings=[
        SecurityFinding(severity="high", kind="sast", status="open"),
        SecurityFinding(severity="medium", kind="sca", status="open"),
        SecurityFinding(severity="low", kind="secret", status="open"),
    ])
    base = score_snapshot(snap, now=NOW)
    changes = overrides_for_rules(["sec.appsec_open"], snap=snap, raw=base.raw)
    assert changes["security.open_weighted"] == 0.5
    assert changes["security.open_secrets"] == 1
    simulated = score_snapshot(snap, overrides=changes, now=NOW, with_recommendations=False)
    rec = next(r for r in base.recommendations if r["rule_id"] == "sec.appsec_open")
    assert rec["expected_delta"] == comparable_score_delta(base, simulated)


def test_appsec_whatif_counts_only_recent_resolutions():
    snap = healthy()
    snap.security = SecurityStats(source="upload", last_scan_at=NOW, findings=[
        SecurityFinding(severity="high", kind="sast", status="open"),
        SecurityFinding(severity="low", kind="secret", status="open"),
        SecurityFinding(severity="medium", kind="sast", status="resolved", resolved_at=NOW - timedelta(days=10)),
        SecurityFinding(severity="medium", kind="sast", status="resolved", resolved_at=NOW - timedelta(days=120)),
    ])
    base = score_snapshot(snap, now=NOW)
    changes = overrides_for_rules(["sec.appsec_open"], snap=snap, raw=base.raw, now=NOW)
    assert changes["security.open_weighted"] == 0.5
    assert round(changes["security.resolved_ratio_90d"], 3) == 0.667


def test_every_rule_id_is_unique_and_known():
    ids = known_rule_ids()
    assert len(ids) >= 20
    assert overrides_for_rules(["nope"]) == {}


def test_recommendations_reference_facts_and_are_sorted():
    snap = healthy()
    snap.files.license_present, snap.files.license_spdx = False, None
    snap.git.bus_factor_365d = 1
    snap.code.test_definition_files = snap.code.test_files = snap.code.test_lines = snap.tree.test_paths = 0
    res = score_snapshot(snap, now=NOW)
    assert len(res.recommendations) >= 2
    priorities = [r["priority"] for r in res.recommendations]
    assert priorities == sorted(priorities, reverse=True)
    for r in res.recommendations:
        assert r["title"] and r["action"] and r["why"]
        assert "{" not in r["title"], "шаблон не подставился"
        assert r["category"] in {"security", "code_health", "activity", "docs", "ci", "issues"}


def test_no_recommendations_for_categories_without_data():
    snap = healthy()
    snap.security = None
    snap.coverage.pop("security", None)
    res = score_snapshot(snap, now=NOW)
    assert all(r["rule_id"] == "evidence.security" for r in res.recommendations if r["category"] == "security")


def test_adding_ci_config_confirms_setup_but_does_not_invent_run_results():
    snap = healthy()
    snap.files.ci_config = snap.files.ci_config_valid = False
    snap.ci.config_present = False
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = []
    base = score_snapshot(snap, now=NOW)
    rec = next(r for r in base.recommendations if r["rule_id"] == "ci.no_config")
    simulated = score_snapshot(snap, overrides=overrides_for_rules(["ci.no_config"]), now=NOW,
                               with_recommendations=False)
    assert base.categories["ci"].score == 0
    assert simulated.categories["ci"].status == "ok"
    assert simulated.raw["ci.success_rate"] is None
    assert simulated.categories["ci"].lower == 50
    assert simulated.categories["ci"].upper == 100
    assert rec["expected_delta"] == comparable_score_delta(base, simulated)


def test_readme_simulation_matches_actual_collection_and_releases_absence_gate():
    from repohealth.collectors.files import _readme_features
    snap = healthy()
    snap.files.readme.present = False
    snap.files.readme.length = 0
    snap.files.readme.content_sections = []
    base = score_snapshot(snap)
    simulated = score_snapshot(snap, overrides=overrides_for_rules(["docs.readme_missing"]), with_recommendations=False)
    snap.files.readme = _readme_features("# Parser\nParses text.\n## Usage\nparse(text)\n## Install\npip install parser\n")
    actual = score_snapshot(snap)
    rec = next(r for r in base.recommendations if r["rule_id"] == "docs.readme_missing")
    assert actual.total == simulated.total > base.total
    assert rec["expected_delta"] == round(actual.total - base.total, 1)


def test_readme_recommendations_follow_content_not_length():
    from repohealth.collectors.files import _readme_features
    snap = healthy()
    snap.files.readme = _readme_features("# Project\nText\n## Usage\n")
    before = score_snapshot(snap)
    assert any(r["rule_id"] == "docs.readme_sections" for r in before.recommendations)
    snap.files.readme.length = 10000
    after = score_snapshot(snap)
    assert before.total == after.total
    assert [r["rule_id"] for r in before.recommendations] == [r["rule_id"] for r in after.recommendations]


def test_test_presence_simulation_matches_actual_evidence():
    snap = healthy()
    snap.code.test_definition_files = 0
    before = score_snapshot(snap)
    simulated = score_snapshot(snap, overrides=overrides_for_rules(["code.no_tests"]), with_recommendations=False)
    snap.code.test_definition_files = 1
    actual = score_snapshot(snap)
    assert simulated.total == actual.total > before.total
