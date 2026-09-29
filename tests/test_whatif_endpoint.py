"""What-if must not invent a delta from a stale persisted baseline."""
import pytest
from fastapi import HTTPException, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.api.main import WhatIfRequest, whatif
from repohealth.db import models as m
from repohealth.methodology.engine import score_snapshot
from tests.scenarios.factory import healthy


@pytest.mark.parametrize("stale_version", [True, False])
def test_whatif_rejects_stale_method_or_mismatched_score(monkeypatch, stale_version):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    snapshot = healthy()
    computed = score_snapshot(snapshot, with_recommendations=False)
    with Session(engine) as session:
        repo = m.Repository(id="h", org_slug="org", slug="healthy",
                            web_url="https://sourcecraft.dev/org/healthy", visibility="public")
        row = m.Snapshot(id="snap", repo_id="h", collected_at=snapshot.collected_at,
                         content_hash=snapshot.content_hash(), schema_version=snapshot.schema_version,
                         size_class=snapshot.size_class, coverage={}, data=snapshot.model_dump(mode="json"))
        session.add_all([repo, row])
        session.flush()
        score = m.Score(id="score", repo_id="h", snapshot_id="snap", **computed.as_row())
        if stale_version:
            score.methodology_version = "obsolete"
        else:
            score.total = (computed.total or 0) + 1
        session.add(score)
        session.commit()
        monkeypatch.setattr("repohealth.api.main._view_or_404", lambda *_args: {"score": {"id": "score"}})
        request = Request({"type": "http", "method": "POST", "path": "/whatif", "headers": []})
        with pytest.raises(HTTPException) as exc:
            whatif("org", "healthy", session, request, WhatIfRequest())
        assert exc.value.status_code == 409
    engine.dispose()
