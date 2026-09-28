from repohealth.collectors.base import CollectorResult
from repohealth.config import Settings
from repohealth.pipeline import needs_shallow_clone
from repohealth.snapshot.models import RepoMeta, SourceStatus, TreeStats


def test_large_or_unreliable_tree_uses_bounded_git_history():
    settings = Settings(_env_file=None)
    meta = RepoMeta(id="r", org="org", slug="repo", web_url="https://example.invalid/repo")
    complete = CollectorResult("tree", SourceStatus.OK, TreeStats(files=300))
    assert needs_shallow_clone(meta, complete, settings) is False

    assert needs_shallow_clone(meta, CollectorResult("tree", SourceStatus.OK, TreeStats(files=settings.large_repo_files)), settings)
    assert needs_shallow_clone(meta, CollectorResult("tree", SourceStatus.PARTIAL, TreeStats(files=300, truncated=True)), settings)
    assert needs_shallow_clone(meta, CollectorResult("tree", SourceStatus.UNAVAILABLE), settings)
    assert needs_shallow_clone(meta, CollectorResult("tree", SourceStatus.ACCESS_RESTRICTED), settings)

    meta.counters["branches"] = 100
    assert needs_shallow_clone(meta, complete, settings)
