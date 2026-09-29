"""Changes must be based on new evidence and remain inside the same user's scope."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.change_explain import explain_change
from repohealth.db import models as m
from repohealth.views import build_repo_view


def _snapshot(repo_id: str, when: datetime, content_hash: str) -> m.Snapshot:
    return m.Snapshot(repo_id=repo_id, collected_at=when, content_hash=content_hash,
                      schema_version="1", size_class="small", coverage={}, data={"facts": []})


def _score(repo_id: str, snapshot_id: str, total: float, docs: float, *, docs_available: bool = True) -> m.Score:
    return m.Score(repo_id=repo_id, snapshot_id=snapshot_id, methodology_version="1.5", total=total,
                   confidence=1.0 if docs_available else 0.83, coverage_pct=100,
                   categories={"docs": {"status": "ok" if docs_available else "no_data", "score": docs if docs_available else None}},
                   explanation={"categories": {"docs": {"title": "Документация", "weight": 17,
                       "status": "ok" if docs_available else "no_data", "score": docs if docs_available else None,
                       "metrics": [
                       {"id": "readme_length", "title": "Размер README", "raw": docs, "norm": docs / 100,
                        "unit": "символов", "display": "plain", "weight": 1}
                   ]}}}, strengths=[], weaknesses=[], flags=[])


def _recommendation(score_id: str, rule_id: str = "readme") -> m.Recommendation:
    return m.Recommendation(score_id=score_id, rule_id=rule_id, category="docs", priority=1,
                            severity="low", title="Дополнить README", problem="", why="", action="",
                            evidence=[], expected_delta=None, delta_note="", effort="low")


def test_change_distinguishes_time_from_rescore_and_method_change():
    t = datetime.now(UTC)
    first, second = _snapshot("repo", t, "same"), _snapshot("repo", t + timedelta(days=1), "same")
    first.id, second.id = "one", "two"
    a, b = _score("repo", "one", 50, 50), _score("repo", "two", 80, 80)
    assert explain_change(a, first, [], b, second, [])["cause"] == "time"
    second.id = first.id
    assert explain_change(a, first, [], b, second, []) is None
    second.id = "two"
    second.content_hash = "different"
    b.methodology_version = "1.6"
    assert explain_change(a, first, [], b, second, []) is None


def test_change_distinguishes_score_progress_from_lost_data():
    t = datetime.now(UTC)
    first, second = _snapshot("repo", t, "one"), _snapshot("repo", t + timedelta(days=1), "two")
    a, b = _score("repo", "one", 50, 50), _score("repo", "two", 80, 80)
    old_rec = _recommendation("one")
    change = explain_change(a, first, [old_rec], b, second, [])
    assert change["cause"] == "evidence"
    assert change["delta"] == 30
    assert change["metric_changes"][0]["before"] == "50 символов"
    assert change["recommendation_changes"][0]["status"] == "no_longer_triggered"

    b.categories["docs"]["status"] = "no_data"
    b.categories["docs"]["score"] = None
    change = explain_change(a, first, [old_rec], b, second, [])
    assert change["delta"] is None
    assert change["category_changes"][0]["kind"] == "lost_data"
    assert change["recommendation_changes"][0]["status"] == "unverifiable"


def test_private_change_never_uses_other_users_analyses():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        repo = m.Repository(id="repo", org_slug="org", slug="private", web_url="https://example.invalid",
                            visibility="private", is_active=False)
        session.add(repo)
        session.flush()
        now = datetime.now(UTC)
        for index, (user, total) in enumerate([("alice", 30), ("bob", 95), ("alice", 70)]):
            when = now + timedelta(days=index)
            snap = _snapshot(repo.id, when, str(index))
            session.add(snap)
            session.flush()
            score = _score(repo.id, snap.id, total, total)
            session.add(score)
            session.flush()
            session.add(m.AnalysisRun(repo_id=repo.id, trigger="user", requested_by=user, kind="full",
                                      status="done", created_at=when, finished_at=when,
                                      snapshot_id=snap.id, score_id=score.id))
        session.commit()
        alice = build_repo_view(session, "org", "private", user_id="alice")
        bob = build_repo_view(session, "org", "private", user_id="bob")
        assert alice["change"]["before"] == 30
        assert alice["change"]["after"] == 70
        assert bob["change"] is None
        assert build_repo_view(session, "org", "private") is None
    engine.dispose()
