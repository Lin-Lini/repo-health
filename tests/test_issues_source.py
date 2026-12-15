"""Incorrect counters.issues=0 must not suppress the dedicated Issues endpoint."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from repohealth.collectors.base import Context
from repohealth.collectors.issues import collect_issues
from repohealth.snapshot.models import RepoMeta, SourceStatus


def test_issues_list_is_used_when_repo_counter_is_zero():
    class Client:
        def issues(self, *_args, **_kwargs):
            return iter([{"slug": "task-1", "status": {"status_type": "initial"},
                          "created_at": "2026-09-29T12:00:00Z"}])

        def issue_comments(self, *_args, **_kwargs):
            return iter([])

    meta = RepoMeta(id="one", org="org", slug="repo", web_url="https://sourcecraft.dev/org/repo",
                    counters={"issues": 0})
    ctx = Context(client=Client(), settings=SimpleNamespace(cap_issues=10, cap_issue_comments_issues=1), meta=meta)
    result = collect_issues(ctx)
    assert result.status == SourceStatus.OK
    assert result.data.total_seen == result.data.open == 1
    assert result.facts[0].url == "https://sourcecraft.dev/org/repo/issues"


@pytest.mark.parametrize("responder,expected", [("helper-bot", None), ("assistant", None), ("alice", 2.0), ("abbott", 2.0), ("owner", None)])
def test_first_response_ignores_self_and_known_bots(responder, expected):
    class Client:
        def issues(self, *_args, **_kwargs):
            return iter([{"slug": "one", "status": {"status_type": "initial"},
                          "author": {"slug": "owner"}, "created_at": "2026-09-29T12:00:00Z"}])

        def issue_comments(self, *_args, **_kwargs):
            return iter([{"author": {"slug": responder}, "created_at": "2026-09-29T14:00:00Z"}])

    ctx = Context(client=Client(), settings=SimpleNamespace(cap_issues=10, cap_issue_comments_issues=1),
                  meta=RepoMeta(id="one", org="org", slug="repo", web_url="https://sourcecraft.dev/org/repo"))
    issue = collect_issues(ctx).data.items[0]
    assert issue.first_response_hours == expected
    assert issue.comments_complete and issue.response_checked


def test_capped_comments_and_missing_identity_cannot_prove_no_response():
    class Client:
        def issues(self, *_args, **_kwargs):
            return iter([{"slug": "one", "status": {"status_type": "initial"},
                          "author": {"slug": "owner"}, "created_at": "2026-09-29T12:00:00Z"}])

        def issue_comments(self, *_args, **_kwargs):
            return iter([{"created_at": "2026-09-29T14:00:00Z"}] * 100)

    ctx = Context(client=Client(), settings=SimpleNamespace(cap_issues=10, cap_issue_comments_issues=1),
                  meta=RepoMeta(id="one", org="org", slug="repo", web_url="https://sourcecraft.dev/org/repo"))
    issue = collect_issues(ctx).data.items[0]
    assert issue.first_response_hours is None
    assert not issue.comments_complete and not issue.response_checked


def test_comment_budget_prioritises_measured_cohort_and_isolates_request_errors():
    from repohealth.sourcecraft.client import ApiError
    now = datetime.now(UTC)
    requested = []

    class Client:
        def issues(self, *_args, **_kwargs):
            return iter([{"slug": slug, "status": {"status_type": "initial"},
                          "author": {"slug": "owner"}, "created_at": (now - timedelta(days=days)).isoformat()}
                         for slug, days in [("young", 1), ("failed", 10), ("measured", 11), ("old", 200)]])

        def issue_comments(self, _org, _repo, slug, **_kwargs):
            requested.append(slug)
            if slug == "failed":
                raise ApiError(500, "temporary failure")
            return iter([])

    ctx = Context(client=Client(), settings=SimpleNamespace(cap_issues=10, cap_issue_comments_issues=2),
                  meta=RepoMeta(id="one", org="org", slug="repo", web_url="https://sourcecraft.dev/org/repo"))
    result = collect_issues(ctx)
    assert requested == ["failed", "measured"]
    issues = {i.slug: i for i in result.data.items}
    assert result.status == SourceStatus.OK and result.data.total_seen == 4
    assert not issues["failed"].response_checked
    assert issues["measured"].response_checked and issues["measured"].comments_complete
    assert not issues["young"].response_checked


@pytest.mark.parametrize("days", [-1, 11])
def test_impossible_comment_time_cannot_prove_no_response(days):
    now = datetime.now(UTC)

    class Client:
        def issues(self, *_args, **_kwargs):
            return iter([{"slug": "one", "author": {"slug": "owner"}, "status": {"status_type": "initial"},
                          "created_at": (now - timedelta(days=10)).isoformat()}])

        def issue_comments(self, *_args, **_kwargs):
            return iter([{"author": {"slug": "person"}, "created_at": (now - timedelta(days=days)).isoformat()}])

    ctx = Context(client=Client(), settings=SimpleNamespace(cap_issues=10, cap_issue_comments_issues=1),
                  meta=RepoMeta(id="one", org="org", slug="repo", web_url="https://sourcecraft.dev/org/repo"))
    assert not collect_issues(ctx).data.items[0].response_checked
