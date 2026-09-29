"""README comparison uses one saved commit and reports possible mismatches conservatively."""
from types import SimpleNamespace

import httpx
import respx

from repohealth.readme_check import check_claims, check_readme

SHA = "a" * 40


def _view():
    base = "https://sourcecraft.dev/org/repo"
    return {"repository": {"org": "org", "slug": "repo", "web_url": base},
            "snapshot": {"collected_at": "2026-09-29T12:00:00Z", "sections": {"meta": {"head_sha": SHA}},
                         "coverage": {"files": {"status": "ok"}, "code": {"status": "ok"}},
                         "facts": [
                             {"key": "files.readme", "value": {"present": True}, "url": base + "/-/blob/main/README.md"},
                             {"key": "files.license", "value": {"present": True, "spdx": "MIT"}, "url": base},
                             {"key": "files.ci_config", "value": True, "url": base + "/-/blob/main/.sourcecraft/ci.yaml"},
                             {"key": "code.test_files", "value": 12, "url": base},
                         ]}}


def test_explicit_readme_claims_match_saved_facts():
    checks = check_claims("# License\nMIT\nRun pytest\nCI: .sourcecraft/ci.yaml", _view())
    assert [item["id"] for item in checks] == ["license", "tests", "ci"]
    assert all(item["status"] == "confirmed" for item in checks)


def test_possible_mismatch_is_not_called_a_lie_and_partial_sources_are_skipped():
    view = _view()
    view["snapshot"]["facts"][1]["value"] = {"present": False, "spdx": None}
    view["snapshot"]["facts"][2]["value"] = False
    view["snapshot"]["facts"][3]["value"] = 0
    checks = check_claims("MIT license. Run pytest. See .sourcecraft/ci.yaml.", view)
    assert len(checks) == 3
    assert all(item["status"] == "review" for item in checks)
    view["snapshot"]["coverage"]["code"]["status"] = "partial"
    assert "tests" not in [item["id"] for item in check_claims("Run pytest", view)]


@respx.mock
def test_readme_is_fetched_only_at_saved_sha():
    url = f"https://raw.sourcecraft.tech/raw/org/repo/{SHA}/README.md"
    route = respx.get(url).mock(return_value=httpx.Response(200, text="# License\nMIT\nRun pytest"))
    result = check_readme(_view(), SimpleNamespace(sc_raw_base="https://raw.sourcecraft.tech"))
    assert result["status"] == "ready"
    assert result["review_count"] == 0
    assert len(route.calls) == 1
