"""AI-разбор сохранённого публичного Score с проверяемыми основаниями."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from repohealth.config import Settings
from repohealth.db import models as m
from repohealth.logging import get_logger

log = get_logger(__name__)
PROMPT_VERSION = "grounded-v2"
YANDEX_CHAT_URL = "https://ai.api.cloud.yandex.net/v1/chat/completions"


def _repo_url(view: dict[str, Any], settings: Settings) -> str:
    repo = view["repository"]
    return f"{settings.public_base_url.rstrip('/')}/repo/{quote(repo['org'], safe='')}/{quote(repo['slug'], safe='')}"


def _evidence_url(keys: list[str], facts: list[dict[str, Any]], fallback: str) -> str:
    for key in keys:
        for fact in facts:
            url = fact.get("url") or ""
            if fact.get("key") == key and url.startswith("https://sourcecraft.dev/"):
                return url
    return fallback


def build_candidates(view: dict[str, Any], settings: Settings) -> list[dict[str, str]]:
    """Отбираем только утверждения, которые следуют из уже сохранённой оценки."""
    score = view.get("score") or {}
    categories = [c for c in view.get("categories") or [] if c.get("status") == "ok" and c.get("score") is not None]
    facts = (view.get("snapshot") or {}).get("facts") or []
    base = _repo_url(view, settings)
    candidates: list[dict[str, str]] = []

    def category_link(category: dict[str, Any]) -> str:
        keys = [key for metric in category.get("metrics") or [] for key in metric.get("evidence") or []]
        return _evidence_url(keys, facts, base + "#metrics")

    if categories:
        weakest = min(categories, key=lambda c: c["score"])
        candidates.append({"id": "weakest", "kind": "observation",
                           "text": f"Самая слабая из оценённых категорий — {weakest['title']}: {weakest['score']}/100.",
                           "evidence_url": category_link(weakest)})
        strongest = max(categories, key=lambda c: c["score"])
        if strongest["id"] != weakest["id"]:
            candidates.append({"id": "strongest", "kind": "observation",
                               "text": f"Самая сильная из оценённых категорий — {strongest['title']}: {strongest['score']}/100.",
                               "evidence_url": category_link(strongest)})
    for kind, metrics in (("risk", score.get("weaknesses") or []),
                          ("strength", score.get("strengths") or [])):
        for index, metric in enumerate(metrics[:2], start=1):
            keys = metric.get("evidence") or []
            label = "Зона риска" if kind == "risk" else "Сильная сторона"
            candidates.append({"id": f"{kind}_{index}", "kind": kind,
                               "text": f"{label}: {metric['title']} — {metric['text']}.",
                               "evidence_url": _evidence_url(keys, facts, base + "#metrics")})
    for index, rec in enumerate((view.get("recommendations") or [])[:3], start=1):
        keys = [e.get("key") for e in rec.get("evidence") or [] if isinstance(e, dict) and e.get("key")]
        candidates.append({"id": f"step_{index}", "kind": "action",
                           "text": f"Шаг {index}: {rec['title']}. {rec['action']}",
                           "evidence_url": _evidence_url(keys, facts, base + "#recommendations")})
    missing = [c["title"] for c in view.get("categories") or [] if c.get("status") != "ok" or c.get("score") is None]
    if missing:
        candidates.append({"id": "missing", "kind": "limitation",
                           "text": f"Нет достаточных данных для категорий: {', '.join(missing)}. Их вес не вошёл в Score.",
                           "evidence_url": base + "#sources"})
    if not candidates and score.get("total") is not None:
        candidates.append({"id": "coverage", "kind": "observation",
                           "text": f"Score рассчитан по доступным данным с охватом {round(score['confidence'] * 100)}%.",
                           "evidence_url": base + "#metrics"})
    return candidates


def _fallback_ids(candidates: list[dict[str, str]]) -> list[str]:
    order = ("risk_1", "step_1", "strongest", "weakest", "risk_2", "step_2", "strength_1", "missing",
             "strength_2", "step_3", "coverage")
    known = {item["id"] for item in candidates}
    return [item for item in order if item in known][:5]


def _fallback_interpretation(score: dict[str, Any], candidates: list[dict[str, str]]) -> str:
    by_id = {item["id"]: item["text"] for item in candidates}
    sentences = [f"{score['verdict']}: Score {score['total']}/100 при охвате данных "
                 f"{round(score['confidence'] * 100)}%."]
    if "strongest" in by_id:
        sentences.append(by_id["strongest"])
    if "risk_1" in by_id:
        sentences.append(by_id["risk_1"])
    elif "weakest" in by_id:
        sentences.append(by_id["weakest"])
    if "step_1" in by_id:
        sentences.append(f"Первый практический шаг: {by_id['step_1'].removeprefix('Шаг 1: ')}")
    if "missing" in by_id:
        sentences.append(by_id["missing"])
    return " ".join(sentences)


def _parse_selection(content: str, candidates: list[dict[str, str]], score: dict[str, Any]) -> tuple[list[str], str]:
    raw = content.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    data = json.loads(raw)
    ids = data.get("ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not 1 <= len(ids) <= 5:
        raise ValueError("модель не вернула 1–5 идентификаторов")
    allowed = {item["id"] for item in candidates}
    if any(not isinstance(item, str) or item not in allowed for item in ids) or len(ids) != len(set(ids)):
        raise ValueError("модель сослалась на неподтверждённый вывод")
    interpretation = data.get("interpretation", "")
    if not isinstance(interpretation, str) or not 80 <= len(interpretation.strip()) <= 900:
        raise ValueError("модель не вернула содержательный разбор")
    if re.search(r"https?://|<[^>]+>", interpretation, flags=re.IGNORECASE):
        raise ValueError("модель добавила внешнюю ссылку или разметку")
    allowed_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", " ".join(
        [str(score.get("total", "")), str(round((score.get("confidence") or 0) * 100)),
         *(item["text"] for item in candidates)])))
    mentioned_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", interpretation))
    if not mentioned_numbers.issubset(allowed_numbers):
        raise ValueError("модель добавила неподтверждённое число")
    return ids, interpretation.strip()


def select_with_yandex(candidates: list[dict[str, str]], score: dict[str, Any],
                       settings: Settings) -> tuple[list[str], str]:
    """Модель объясняет приоритеты по сохранённым фактам; новые числа отклоняются."""
    model = f"gpt://{settings.yandex_ai_folder_id}/{settings.yandex_ai_model}"
    facts = [{"id": item["id"], "kind": item["kind"], "text": item["text"]} for item in candidates]
    prompt = (
        "Ты аналитик состояния репозиториев. По данным ниже напиши для владельца полезный разбор "
        "на русском языке: что работает хорошо, какой риск важнее всего, с чего начать улучшение "
        "и насколько полный набор данных. 3–5 связанных предложений, 300–650 символов. "
        "Не выдумывай метрики, причины, события и числа. Все числа бери дословно из входных данных. "
        "Если данных о безопасности нет, не называй репозиторий безопасным. "
        "Выбери от 1 до 5 ID тезисов, которые подтверждают разбор. "
        "Верни только JSON с полями ids (массив ID) и interpretation (связный текст); без Markdown и URL.\n"
        + json.dumps({"score": score.get("total"),
                      "coverage_percent": round((score.get("confidence") or 0) * 100),
                      "verdict": score.get("verdict"), "facts": facts}, ensure_ascii=False)
    )
    with httpx.Client(timeout=20.0) as client:
        response = client.post(YANDEX_CHAT_URL,
                               headers={"Authorization": f"Api-Key {settings.yandex_ai_api_key}"},
                               json={"model": model, "temperature": 0.2, "max_tokens": 650,
                                     "messages": [{"role": "user", "content": prompt}]})
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise ValueError("пустой ответ модели")
    return _parse_selection(content, candidates, score)


def _result(view: dict[str, Any], candidates: list[dict[str, str]], ids: list[str], source: str,
            interpretation: str | None = None) -> dict[str, Any]:
    score = view["score"]
    by_id = {item["id"]: item for item in candidates}
    return {"status": "ready", "score_id": score["id"], "source": source,
            "headline": f"{score['verdict']} · Score {score['total']}/100 · охват {round(score['confidence'] * 100)}%",
            "interpretation": interpretation or _fallback_interpretation(score, candidates),
            "items": [by_id[item] for item in ids],
            "note": "Разбор создан YandexGPT по сохранённым фактам; Score рассчитан независимо от модели."
            if source == "yandexgpt" else "Сводка собрана по правилам. Для AI-приоритизации нужен ключ Yandex AI Studio."}


def _within_quota(settings: Settings, actor: str | None) -> bool:
    if actor is None:  # Только внутренние вызовы и unit-тесты; HTTP передаёт IP клиента.
        return True
    hour = datetime.now(UTC).strftime("%Y%m%d%H")
    day = datetime.now(UTC).strftime("%Y%m%d")
    actor_hash = hashlib.sha256(f"{settings.session_secret}:{actor}".encode()).hexdigest()[:24]
    try:
        with redis.Redis.from_url(settings.redis_url, socket_timeout=1, socket_connect_timeout=1) as client:
            with client.pipeline() as pipe:
                pipe.incr(f"ai-summary:hour:{hour}:{actor_hash}")
                pipe.expire(f"ai-summary:hour:{hour}:{actor_hash}", 3700)
                pipe.incr(f"ai-summary:day:{day}")
                pipe.expire(f"ai-summary:day:{day}", 90000)
                personal, _, global_count, _ = pipe.execute()
        return personal <= 10 and global_count <= 200
    except redis.RedisError:
        log.exception("ai_summary.quota_unavailable")
        return False


def get_or_generate(session: Session, view: dict[str, Any], settings: Settings, actor: str | None = None) -> dict[str, Any]:
    score = view.get("score") or {}
    if not score.get("id") or score.get("total") is None:
        return {"status": "unavailable", "detail": "Сводка появится после расчёта Score."}
    candidates = build_candidates(view, settings)
    if not settings.yandex_ai_api_key or not settings.yandex_ai_folder_id:
        return _result(view, candidates, _fallback_ids(candidates), "rules")

    cache_key = hashlib.sha256(f"{score['id']}:{PROMPT_VERSION}:{settings.yandex_ai_model}".encode()).hexdigest()
    row = session.get(m.AiSummary, cache_key)
    if row and row.state == "ready" and row.data:
        return row.data
    now = datetime.now(UTC)
    updated_at = row.updated_at if row else None
    if updated_at is not None:
        updated_at = updated_at.astimezone(UTC) if updated_at.tzinfo else updated_at.replace(tzinfo=UTC)
    if row and row.state == "pending" and updated_at and now - updated_at < timedelta(seconds=45):
        return {"status": "pending", "retry_after": 2}
    if not _within_quota(settings, actor):
        result = _result(view, candidates, _fallback_ids(candidates), "rules")
        result["note"] = "Лимит запросов к модели достигнут; показана проверенная сводка по правилам."
        return result
    if row is None:
        row = m.AiSummary(cache_key=cache_key, score_id=score["id"], state="pending", updated_at=now)
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return {"status": "pending", "retry_after": 2}
    else:
        row.state, row.updated_at = "pending", now
        session.commit()

    try:
        ids, interpretation = select_with_yandex(candidates, score, settings)
        result = _result(view, candidates, ids, "yandexgpt", interpretation)
        row = session.get(m.AiSummary, cache_key)
        row.state, row.data, row.updated_at = "ready", result, datetime.now(UTC)
        session.commit()
        return result
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        log.exception("ai_summary.generation_failed", score_id=score["id"])
        row = session.get(m.AiSummary, cache_key)
        if row and row.state == "pending":
            session.delete(row)
            session.commit()
        result = _result(view, candidates, _fallback_ids(candidates), "rules")
        result["note"] = "Модель сейчас недоступна; показана проверенная сводка по правилам. Можно повторить позже."
        return result
