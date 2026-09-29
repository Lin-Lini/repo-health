"""Offline rescoring must never publish a user's private snapshot."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.db import models as m
from repohealth.rescore import _latest_snapshot


def test_rescore_selects_shared_snapshot_even_when_user_snapshot_is_newer():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as session:
        repo = m.Repository(id="repo-id", org_slug="org", slug="repo",
                            web_url="https://sourcecraft.dev/org/repo", visibility="public")
        session.add(repo)
        for who, at in ((None, now - timedelta(hours=1)), ("alice", now)):
            run = m.AnalysisRun(repo_id=repo.id, trigger="user" if who else "schedule",
                                requested_by=who, kind="full", status="done")
            session.add(run)
            session.flush()
            session.add(m.Snapshot(repo_id=repo.id, run_id=run.id, collected_at=at,
                                   content_hash=who or "shared", schema_version="1",
                                   size_class="small", coverage={}, data={}))
        session.flush()
        assert _latest_snapshot(session, repo).content_hash == "shared"
    engine.dispose()
