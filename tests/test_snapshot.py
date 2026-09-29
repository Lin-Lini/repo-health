from datetime import UTC, datetime

from repohealth.snapshot.models import Coverage, RepoMeta, Snapshot, SourceStatus


def _meta() -> RepoMeta:
    return RepoMeta(id="x", org="o", slug="r", web_url="https://sourcecraft.dev/o/r")


def test_content_hash_ignores_collection_time_and_coverage_duration():
    a = Snapshot(collected_at=datetime(2026, 1, 1, tzinfo=UTC), meta=_meta(), coverage={"issues": Coverage(status=SourceStatus.OK, seconds=1.0)})
    b = Snapshot(collected_at=datetime(2026, 2, 2, tzinfo=UTC), meta=_meta(), coverage={"issues": Coverage(status=SourceStatus.OK, seconds=9.0)})
    assert a.content_hash() == b.content_hash()


def test_content_hash_changes_with_data():
    a = Snapshot(collected_at=datetime(2026, 1, 1, tzinfo=UTC), meta=_meta())
    m2 = _meta()
    m2.description = "changed"
    b = Snapshot(collected_at=datetime(2026, 1, 1, tzinfo=UTC), meta=m2)
    assert a.content_hash() != b.content_hash()


def test_content_hash_changes_when_source_completeness_status_changes():
    when = datetime(2026, 1, 1, tzinfo=UTC)
    full = Snapshot(collected_at=when, meta=_meta(), coverage={"issues": Coverage(status=SourceStatus.OK)})
    partial = Snapshot(collected_at=when, meta=_meta(), coverage={"issues": Coverage(status=SourceStatus.PARTIAL)})
    assert full.content_hash() != partial.content_hash()
