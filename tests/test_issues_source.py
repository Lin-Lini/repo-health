"""Incorrect counters.issues=0 must not suppress the dedicated Issues endpoint."""
from types import SimpleNamespace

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
