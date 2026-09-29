import pytest

from repohealth.collectors.base import CollectorResult
from repohealth.config import Settings
from repohealth.pipeline import needs_shallow_clone, size_class
from repohealth.snapshot.models import RepoMeta, SourceStatus, TreeStats


@pytest.mark.parametrize("counter,limit", [
    ("files", 10_000),
    ("commits", 20_000),
    ("size_bytes", 500 * 1024 * 1024),
])
def test_large_repository_metadata_limits_history_before_clone(counter, limit):
    settings = Settings(_env_file=None)
    meta = RepoMeta(id="r", org="o", slug="r", web_url="https://sourcecraft.dev/o/r", counters={counter: limit})
    tree = CollectorResult("tree", SourceStatus.OK, TreeStats(files=100))
    assert needs_shallow_clone(meta, tree, settings)
    if counter == "size_bytes":
        assert size_class(100, None, limit, settings) == "large"


def test_small_repository_keeps_full_history_when_tree_is_complete():
    settings = Settings(_env_file=None)
    meta = RepoMeta(id="r", org="o", slug="r", web_url="https://sourcecraft.dev/o/r",
                    counters={"files": 100, "commits": 250, "size_bytes": 100_000})
    tree = CollectorResult("tree", SourceStatus.OK, TreeStats(files=100))
    assert not needs_shallow_clone(meta, tree, settings)
