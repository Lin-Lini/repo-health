"""AI may explain evidence-backed conclusions but cannot change a Score or add new numbers."""
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import respx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from repohealth.ai_summary import YANDEX_CHAT_URL, _parse_selection, build_candidates, get_or_generate, select_with_yandex
from repohealth.db import models as m


def _settings(key=""):
    return SimpleNamespace(public_base_url="https://example.test", yandex_ai_api_key=key,
                           yandex_ai_folder_id="folder", yandex_ai_model="yandexgpt/latest")


def _view(score_id="score-1"):
    return {
        "repository": {"org": "org", "slug": "repo"},
        "score": {"id": score_id, "total": 52.0, "confidence": 0.82, "verdict": "Среднее состояние",
                  "weaknesses": [{"title": "Качество README", "text": "35%", "evidence": ["files.readme"]}],
                  "strengths": [{"title": "Регулярность изменений", "text": "81%", "evidence": []}]},
        "categories": [
            {"id": "docs", "title": "Документация", "score": 35.0, "status": "ok",
             "metrics": [{"evidence": ["files.readme"]}]},
            {"id": "activity", "title": "Активность", "score": 81.0, "status": "ok", "metrics": []},
            {"id": "security", "title": "Безопасность", "score": None, "status": "no_data", "metrics": []},
        ],
        "recommendations": [{"title": "Добавить README", "action": "Опишите запуск и назначение проекта.",
                             "evidence": [{"key": "files.readme"}]}],
        "snapshot": {"facts": [{"key": "files.readme", "url": "https://sourcecraft.dev/org/repo/blob/main/README.md"}]},
    }


def test_model_selection_cannot_inject_unsupported_text():
    candidates = build_candidates(_view(), _settings())
    assert candidates[0]["id"] == "weakest"
    assert candidates[0]["evidence_url"].startswith("https://sourcecraft.dev/")
    good = '{"ids":["weakest","step_1"],"interpretation":"Документация получила 35 из 100, поэтому начните с README. Активность проекта оценена выше; этот вывод основан на сохранённых метриках."}'
    assert _parse_selection(good, candidates, _view()["score"])[0] == ["weakest", "step_1"]
    with pytest.raises(ValueError):
        _parse_selection(good.replace("weakest", "all_good"), candidates, _view()["score"])
    with pytest.raises(ValueError):
        _parse_selection(good.replace("35 из 100", "999 из 100"), candidates, _view()["score"])


@respx.mock
def test_yandex_request_uses_yandexgpt_and_accepts_only_known_ids():
    route = respx.post(YANDEX_CHAT_URL).mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": '{"ids":["weakest","step_1"],"interpretation":"Документация оценена в 35 из 100, что делает её заметной зоной риска. Начните с README; активность проекта выглядит сильнее по сохранённым данным."}'}}],
    }))
    candidates = build_candidates(_view(), _settings())
    ids, interpretation = select_with_yandex(candidates, _view()["score"], _settings("secret"))
    assert ids == ["weakest", "step_1"]
    assert "Документация" in interpretation
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Api-Key secret"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content)["model"] == "gpt://folder/yandexgpt/latest"


def test_summary_is_cached_per_score_and_model_text_is_not_displayed(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    calls = []

    def choose(candidates, score, settings):
        calls.append(candidates)
        return ["weakest", "step_1"], "Документация сейчас слабее других категорий и требует внимания к README. Данные об активности лучше, поэтому начните именно с описания проекта."

    monkeypatch.setattr("repohealth.ai_summary.select_with_yandex", choose)
    with Session(engine) as session:
        session.add(m.Repository(id="repo-1", org_slug="org", slug="repo", web_url="https://sourcecraft.dev/org/repo"))
        session.add(m.Snapshot(id="snap-1", repo_id="repo-1", collected_at=datetime.now(UTC),
                               content_hash="hash", schema_version="1", size_class="small", coverage={}, data={}))
        session.add(m.Score(id="score-1", repo_id="repo-1", snapshot_id="snap-1", methodology_version="1.6",
                            total=52, confidence=0.82, coverage_pct=82, categories={}, explanation={},
                            strengths=[], weaknesses=[], flags=[]))
        session.commit()
        first = get_or_generate(session, _view(), _settings("test-key"))
        second = get_or_generate(session, _view(), _settings("test-key"))
        assert first == second
        assert first["source"] == "yandexgpt"
        assert "Документация" in first["interpretation"]
        assert [item["id"] for item in first["items"]] == ["weakest", "step_1"]
        assert len(calls) == 1
        assert session.query(m.AiSummary).count() == 1
    engine.dispose()


def test_no_key_uses_explicit_rules_fallback_without_cache():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    m.Base.metadata.create_all(engine)
    with Session(engine) as session:
        result = get_or_generate(session, _view(), _settings())
        assert result["source"] == "rules"
        assert "Качество README" in result["interpretation"]
        assert "Добавить README" in result["interpretation"]
        assert session.query(m.AiSummary).count() == 0
    engine.dispose()
