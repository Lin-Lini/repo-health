"""Every evaluated number can be traced to saved source inputs."""
from repohealth.methodology.engine import score_snapshot
from repohealth.views import view_from_score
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
