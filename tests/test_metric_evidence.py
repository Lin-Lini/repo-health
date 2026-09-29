"""Every evaluated number can be traced to saved source inputs."""
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import ReleasesStats, SourceStatus
from repohealth.views import _assemble, view_from_score
from tests.scenarios.factory import healthy


def test_scored_metrics_have_fact_links_without_changing_snapshot():
    snapshot = healthy()
    before = snapshot.content_hash()
    result = score_snapshot(snapshot)
    view = view_from_score(snapshot, result)
    facts = {fact["key"]: fact for fact in view["snapshot"]["facts"]}
    evaluated = [metric for category in view["categories"] for metric in category["metrics"] if metric["has_data"]]

    assert evaluated
    assert all(any(key in facts for key in metric["evidence"]) for metric in evaluated)
    release = facts["metric.activity.release_recency_days"]
    assert release["value"]["saved_inputs"]["latest_tag_at"]
    assert release["url"].endswith("/releases")
    assert snapshot.content_hash() == before
    assert not snapshot.facts  # View-time explanation did not rewrite the immutable capture.


def test_recommendations_reference_saved_facts_even_for_older_snapshots():
    snapshot = healthy()
    snapshot.files.linters = []
    snapshot.files.editorconfig = False
    snapshot.files.lockfiles = []
    snapshot.files.lockfile_required_manifests = ["pyproject.toml"]
    snapshot.files.unlocked_manifests = ["pyproject.toml"]
    snapshot.releases = ReleasesStats()
    snapshot.coverage["releases"].status = SourceStatus.NOT_APPLICABLE
    result = score_snapshot(snapshot)
    view = view_from_score(snapshot, result)
    facts = {fact["key"]: fact for fact in view["snapshot"]["facts"]}
    recommendations = {rec["rule_id"]: rec for rec in view["recommendations"]}

    for rule_id in ("code.tooling", "code.lockfile", "activity.no_releases"):
        assert rule_id in recommendations
        assert all(item["key"] in facts for item in recommendations[rule_id]["evidence"])
    assert facts["files.tooling"]["value"]["linters"]["count"] == 0
    assert facts["files.dependencies"]["value"]["unlocked_manifests"]["sample"] == ["pyproject.toml"]
    assert facts["releases.count"]["value"] == 0
    assert facts["tags.count"]["value"] == 0
    assert not snapshot.facts


def test_missing_description_recommendation_has_saved_evidence():
    snapshot = healthy()
    snapshot.meta.description = ""
    result = score_snapshot(snapshot)
    view = view_from_score(snapshot, result)
    recommendation = next(r for r in view["recommendations"] if r["rule_id"] == "docs.description")
    evidence = recommendation["evidence"]
    facts = {fact["key"]: fact for fact in view["snapshot"]["facts"]}

    assert evidence == [{"key": "meta.description", "url": snapshot.meta.web_url}]
    assert facts["meta.description"]["value"] == ""

    saved = [{**recommendation, "evidence": []}]
    restored = _assemble(view["repository"], None, view["snapshot"], saved, None, [])
    assert restored["recommendations"][0]["evidence"] == evidence


def test_missing_file_evidence_links_to_repository_in_old_reports():
    repo = {"web_url": "https://sourcecraft.dev/org/repo"}
    missing_url = "https://sourcecraft.dev/org/repo/-/blob/main/README.md"
    snapshot = {"facts": [{"key": "files.readme", "value": {"present": False}, "url": missing_url}],
                "sections": {}}
    recommendations = [{"rule_id": "docs.readme_missing", "evidence": [
        {"key": "files.readme", "url": missing_url},
        {"key": "страница в SourceCraft", "url": missing_url},
    ]}]

    view = _assemble(repo, None, snapshot, recommendations, None, [])

    assert view["snapshot"]["facts"][0]["url"] == repo["web_url"]
    assert view["recommendations"][0]["evidence"] == [{"key": "files.readme", "url": repo["web_url"]}]
