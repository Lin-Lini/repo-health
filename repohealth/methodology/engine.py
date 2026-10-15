"""Интерпретатор методики: methodology.yaml × снапшот → Score с объяснением.

Чистая детерминированная функция: никаких обращений к сети или БД. Веса перенормируются по доступным метрикам
и категориям, «нет данных» не штрафуется, gates ограничивают категории сверху, модификаторы реализуют антинакрутку.
"""
from __future__ import annotations

import ast
import math
import operator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from repohealth.format import fmt_value
from repohealth.methodology.metrics import compute_raw
from repohealth.snapshot.models import Snapshot, SourceStatus

METHODOLOGY_PATH = Path(__file__).with_name("methodology.yaml")


@lru_cache
def load_methodology(path: str | None = None) -> dict[str, Any]:
    with open(path or METHODOLOGY_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------- нормализаторы
def normalize(value: Any, spec: dict[str, Any]) -> float | None:
    if value is None:
        return None
    fn = spec["fn"]
    if fn == "bool":
        b = _to_bool(value)
        return None if b is None else 1.0 if b else 0.0
    x = _to_float(value)
    if x is None:
        return None
    if fn == "ratio":
        return _clamp(x)
    if fn == "linear":
        lo, hi = float(spec["lo"]), float(spec["hi"])
        if lo == hi:
            return 1.0 if x >= hi else 0.0
        return _clamp((x - lo) / (hi - lo))
    if fn == "log_saturate":
        return _clamp(1 - math.exp(-max(x, 0) / float(spec["k"])))
    if fn == "recency":
        return _clamp(math.exp(-max(x, 0) / float(spec["tau"])))
    if fn == "steps":
        out = 0.0
        for threshold, val in spec["steps"]:
            if x >= float(threshold):
                out = float(val)
        return _clamp(out)
    raise ValueError(f"unknown normalizer {fn}")


def _to_float(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float) and math.isfinite(value):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in {"true", "yes", "1", "да"}:
            return True
        if v in {"false", "no", "0", "нет"}:
            return False
    return None


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, round(v, 4)))


_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}

_ALLOWED_NAMES = {"raw", "norm", "cat"}


def _safe_expr(node: ast.AST, scope: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _safe_expr(node.body, scope)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in _ALLOWED_NAMES:
            return scope[node.id]
        if node.id in {"True", "False", "None"}:
            return {"True": True, "False": False, "None": None}[node.id]
        raise ValueError(f"name is not allowed: {node.id}")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(_safe_expr(value, scope) for value in node.values)
        if isinstance(node.op, ast.Or):
            return any(_safe_expr(value, scope) for value in node.values)
        raise ValueError("bool op is not allowed")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _safe_expr(node.operand, scope)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_safe_expr(node.left, scope), _safe_expr(node.right, scope))
    if isinstance(node, ast.Compare):
        left = _safe_expr(node.left, scope)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = _safe_expr(comparator, scope)
            fn = _CMP_OPS.get(type(op))
            if fn is None or not fn(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Subscript):
        container = _safe_expr(node.value, scope)
        key = _safe_expr(node.slice, scope)
        return container[key]
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            target = _safe_expr(node.func.value, scope)
            if not isinstance(target, dict):
                raise ValueError("get target is not a dict")
            args = [_safe_expr(arg, scope) for arg in node.args]
            if len(args) not in (1, 2) or node.keywords:
                raise ValueError("dict.get accepts one or two positional args")
            return target.get(*args)
        if isinstance(node.func, ast.Name) and node.func.id in {"min", "max"}:
            args = [_safe_expr(arg, scope) for arg in node.args]
            if node.keywords:
                raise ValueError("keywords are not allowed")
            return {"min": min, "max": max}[node.func.id](*args)
    raise ValueError(f"expression node is not allowed: {type(node).__name__}")


def _eval(expr: str, raw: dict[str, Any], norm: dict[str, float | None], cat: dict[str, float | None]) -> bool:
    try:
        tree = ast.parse(expr, mode="eval")
        return bool(_safe_expr(tree, {"raw": raw, "norm": norm, "cat": cat}))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- результат
@dataclass
class MetricResult:
    id: str
    category: str
    title: str
    unit: str
    display: str
    weight: float
    raw: Any
    norm: float | None
    contribution: float | None
    evidence: list[str] = field(default_factory=list)
    state: str = "observed"
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class CategoryResult:
    id: str
    title: str
    weight: float
    status: str                     # ok / no_data / empty
    score: float | None             # 0..100
    raw_score: float | None         # до gates/модификаторов
    coverage: float
    metrics: list[MetricResult]
    gates: list[dict[str, Any]] = field(default_factory=list)
    modifiers: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    lower: float | None = None
    upper: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "weight": self.weight, "status": self.status, "score": self.score, "raw_score": self.raw_score,
                "coverage": self.coverage, "gates": self.gates, "modifiers": self.modifiers, "reason": self.reason,
                "lower": self.lower, "upper": self.upper, "metrics": [m.as_dict() for m in self.metrics]}


@dataclass
class ScoreResult:
    methodology_version: str
    total: float | None
    confidence: float
    coverage_pct: float
    categories: dict[str, CategoryResult]
    raw: dict[str, Any]
    flags: list[str]
    strengths: list[dict[str, Any]]
    weaknesses: list[dict[str, Any]]
    no_data: list[dict[str, Any]]
    recommendations: list[dict[str, Any]] = field(default_factory=list)
    computed_at: datetime | None = None
    assessment: dict[str, Any] = field(default_factory=dict)

    def as_row(self) -> dict[str, Any]:
        return {
            "methodology_version": self.methodology_version, "total": self.total, "confidence": self.confidence, "coverage_pct": self.coverage_pct,
            "categories": {k: {"score": v.score, "status": v.status, "coverage": v.coverage, "title": v.title, "weight": v.weight, "lower": v.lower, "upper": v.upper} for k, v in self.categories.items()},
            "explanation": {"formula": explain_formula(self), "assessment": self.assessment, "categories": {k: v.as_dict() for k, v in self.categories.items()}, "raw": _jsonable(self.raw), "no_data": self.no_data},
            "strengths": self.strengths, "weaknesses": self.weaknesses, "flags": self.flags,
        }


def comparable_score_delta(base: ScoreResult, simulated: ScoreResult) -> float | None:
    """Разница Score имеет смысл только при неизменном наборе оценённых категорий."""
    if base.total is None or simulated.total is None or base.methodology_version != simulated.methodology_version:
        return None
    if any(base.categories[cid].status != simulated.categories[cid].status for cid in base.categories):
        return None
    if base.assessment.get("basis") != simulated.assessment.get("basis"):
        return None
    return round(simulated.total - base.total, 1)


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}


# ---------------------------------------------------------------- расчёт
def score_snapshot(snap: Snapshot, overrides: dict[str, Any] | None = None, methodology: dict[str, Any] | None = None,
                   now: datetime | None = None, with_recommendations: bool = True) -> ScoreResult:
    """Evaluate evidence as of collection time, unless a scenario explicitly supplies another time."""
    meth = methodology or load_methodology()
    reference_at = now or snap.collected_at
    raw, evidence = compute_raw(snap, now=reference_at,
                                max_security_scan_age_days=int(meth.get("max_security_scan_age_days", 90)),
                                max_ci_run_age_days=int(meth.get("max_ci_run_age_days", 90)))
    if meth.get("aggregation") == "evidence_bounds":
        from repohealth.methodology.evidence import evaluate

        return evaluate(snap, raw, evidence, meth, reference_at, overrides, with_recommendations)
    if overrides:
        raw.update(overrides)
    norm: dict[str, float | None] = {}
    results: dict[str, list[MetricResult]] = {c: [] for c in meth["categories"]}
    for spec in meth["metrics"]:
        value = raw.get(spec["id"])
        n = normalize(value, spec["normalize"])
        norm[spec["id"]] = n
        results[spec["category"]].append(MetricResult(spec["id"], spec["category"], spec["title"], spec.get("unit", ""),
                                                      spec.get("display", "plain"), float(spec["weight"]),
                                                      value, n, None, evidence.get(spec["id"], [])))
    categories: dict[str, CategoryResult] = {}
    cat_scores: dict[str, float | None] = {}
    flags: list[str] = []
    if snap.meta.is_empty or snap.size_class == "empty":
        flags.append("empty_repository")
    min_cov = float(meth.get("min_category_coverage", 0.5))
    for cid, cspec in meth["categories"].items():
        ms = results[cid]
        total_w = sum(m.weight for m in ms)
        avail = [m for m in ms if m.norm is not None]
        cov = sum(m.weight for m in avail) / total_w if total_w else 0.0
        if "empty_repository" in flags:
            categories[cid] = CategoryResult(cid, cspec["title"], float(cspec["weight"]), "empty", None, None, 0.0, ms, reason="пустой репозиторий")
            cat_scores[cid] = None
            continue
        # SourceCraft CI lives in .sourcecraft/ci.yaml. If the complete file
        # inventory proves that this config is absent, there can be no CI runs
        # for the current revision. Do not invent values for run metrics: the
        # category is zero on the structural fact alone, with its low metric
        # coverage still visible in the explanation.
        ci_absent = (cid == "ci" and snap.source_status("files") == SourceStatus.OK
                     and snap.source_status("tree") == SourceStatus.OK
                     and snap.files is not None and not snap.files.ci_config
                     and raw.get("ci.config_present") is False
                     and not (snap.ci and (snap.ci.runs or snap.ci.pr_workflow_statuses)))
        if ci_absent:
            for metric in avail:
                metric.contribution = 0.0
            categories[cid] = CategoryResult(
                cid, cspec["title"], float(cspec["weight"]), "ok", 0.0, 0.0,
                round(cov, 3), ms,
                reason="Отсутствие SourceCraft CI подтверждено: .sourcecraft/ci.yaml не найден в полном дереве файлов",
            )
            cat_scores[cid] = 0.0
            continue
        if cov < min_cov or not avail:
            reason = _no_data_reason(snap, cid, raw)
            categories[cid] = CategoryResult(cid, cspec["title"], float(cspec["weight"]), "no_data", None, None, round(cov, 3), ms, reason=reason)
            cat_scores[cid] = None
            continue
        aw = sum(m.weight for m in avail)
        for m in avail:
            m.contribution = round(m.weight / aw * (m.norm or 0.0) * 100, 2)
        raw_score = round(sum(m.contribution or 0.0 for m in avail), 2)
        score = raw_score
        cres = CategoryResult(cid, cspec["title"], float(cspec["weight"]), "ok", score, raw_score, round(cov, 3), ms)
        for mod in meth.get("modifiers", []):
            if mod["category"] == cid and _eval(mod["when"], raw, norm, cat_scores):
                factor = float(raw.get(mod["multiply_by_raw"], 1.0))
                score = round(score * factor, 2)
                cres.modifiers.append({"id": mod["id"], "title": mod["title"], "factor": round(factor, 3)})
                if mod.get("flag"):
                    flags.append(mod["flag"])
        for gate in meth.get("gates", []):
            if gate["category"] == cid and _eval(gate["when"], raw, norm, cat_scores):
                cres.gates.append({"id": gate["id"], "title": gate["title"], "cap": gate["cap"], "applied": score > gate["cap"]})
                score = min(score, float(gate["cap"]))
        cres.score = round(score, 1)
        categories[cid] = cres
        cat_scores[cid] = cres.score

    available = {k: v for k, v in categories.items() if v.status == "ok"}
    total_weight = sum(float(c["weight"]) for c in meth["categories"].values())
    avail_weight = sum(v.weight for v in available.values())
    confidence = round(avail_weight / total_weight, 3) if total_weight else 0.0
    total = round(sum(v.weight * (v.score or 0.0) for v in available.values()) / avail_weight, 1) if avail_weight else None
    if total is not None and len(available) < int(meth.get("low_confidence_categories", 3)):
        flags.append("low_confidence")
    if raw.get("ci.access_restricted"):
        flags.append("ci_access_restricted")
    all_metrics = [m for ms in results.values() for m in ms]
    n_avail = sum(1 for m in all_metrics if m.norm is not None)
    coverage_pct = round(100 * n_avail / len(all_metrics), 1) if all_metrics else 0.0
    st, wk = float(meth.get("strengths_threshold", 0.8)), float(meth.get("weaknesses_threshold", 0.3))
    strengths = [_mref(m) for m in all_metrics if m.norm is not None and m.norm >= st and m.weight >= 2 and categories[m.category].status == "ok"]
    weaknesses = [_mref(m) for m in all_metrics if m.norm is not None and m.norm <= wk and m.weight >= 2 and categories[m.category].status == "ok"]
    no_data = [{"id": m.id, "category": m.category, "title": m.title, "reason": categories[m.category].reason or _metric_reason(snap, m.id)}
               for m in all_metrics if m.norm is None and "empty_repository" not in flags]
    result = ScoreResult(str(meth["version"]), total, confidence, coverage_pct, categories, raw, sorted(set(flags)), strengths, weaknesses, no_data, computed_at=datetime.now(UTC))
    if with_recommendations and total is not None:
        from repohealth.recommend.engine import recommend

        result.recommendations = recommend(snap, result, methodology=meth, now=reference_at)
    return result


def _mref(m: MetricResult) -> dict[str, Any]:
    return {"id": m.id, "category": m.category, "title": m.title, "raw": m.raw, "norm": m.norm, "unit": m.unit,
            "display": m.display, "text": fmt_value(m.raw, m.unit, m.display), "evidence": m.evidence}


def _no_data_reason(snap: Snapshot, cid: str, raw: dict[str, Any]) -> str:
    src = {"security": "security", "code_health": "code", "activity": "git", "docs": "files", "ci": "ci", "issues": "issues"}[cid]
    cov = snap.coverage.get(src)
    if cid == "ci" and raw.get("ci.access_restricted"):
        return "запуски CI видны только участникам репозитория, а в merge-checks PR нет данных о workflow"
    if cid == "ci" and raw.get("ci.run_history_stale"):
        return "нет датированных завершённых прогонов CI за последние 90 дней"
    if cid == "security" and raw.get("security.scan_unverified"):
        return "дата загруженного скана неизвестна или старше 90 дней; текущая безопасность не подтверждена"
    if cid == "security" and snap.security and snap.security.source == "pr_comments":
        return "комментарии AppSec в PR не содержат проверяемых статусов и критичности уязвимостей"
    if cid == "security" and cov and (cov.note or "").startswith("данные AppSec недоступны через API"):
        return "подтверждённые результаты AppSec недоступны; отсутствие записей не означает отсутствие уязвимостей"
    if cov is None:
        return "источник не собирался"
    if cov.status == "not_applicable":
        return cov.note or "у репозитория нет таких данных"
    if cov.status == "access_restricted":
        return cov.note or "нет доступа к источнику"
    if cov.status == "unavailable":
        return f"источник временно недоступен: {cov.error[:120]}" if cov.error else "источник временно недоступен"
    if cid == "security":
        return "подтверждённые результаты AppSec недоступны; отсутствие записей не означает отсутствие уязвимостей"
    if cid == "issues" and cov.status == "partial":
        return "список issues усечён; доли и времена по неполной выборке могут ввести в заблуждение"
    if cid == "code_health" and snap.code and snap.code.truncated:
        return "просмотрена только часть кода; отсутствие тестов и плотность TODO не подтверждены"
    if cid == "code_health":
        return "в репозитории не найден код на поддерживаемых языках"
    return "недостаточно данных для расчёта категории"


def _metric_reason(snap: Snapshot, metric_id: str) -> str:
    if snap.code and snap.code.truncated and metric_id in {
        "code.todo_density", "code.todo_old_share", "code.tests_ratio", "code.heavy_files_share"
    }:
        return "просмотрена только часть кода; показатель не рассчитан по неполной выборке"
    if snap.source_status("pulls") == SourceStatus.PARTIAL and metric_id in {
        "activity.merged_prs_90d", "activity.pr_authors_365d"
    }:
        return "список pull requests усечён; счётчик по неполной выборке не показан"
    if snap.source_status("issues") == SourceStatus.PARTIAL and metric_id.startswith("issues."):
        return "список issues усечён; показатель по неполной выборке не рассчитан"
    if metric_id == "docs.license" and snap.meta.visibility != "public":
        return "для приватного репозитория публичная лицензия не требуется"
    reasons = {
        "code.lockfile": "манифест зависимостей не найден — lockfile не требуется",
        "code.todo_old_share": "давность TODO не определена (нет blame или TODO отсутствуют)",
        "activity.release_recency_days": "в репозитории нет релизов и тегов",
        "activity.merged_prs_90d": "в репозитории нет pull requests",
        "activity.pr_authors_365d": "в репозитории нет pull requests",
        "activity.bus_factor": "нет коммитов за год",
        "ci.success_rate": "нет данных о прогонах: запуски CI закрыты или ещё не выполнялись",
        "ci.last_status_ok": "нет данных о прогонах",
        "ci.flakiness": "меньше 5 прогонов",
        "ci.duration_median_min": "длительность прогонов доступна только участникам репозитория",
        "ci.pr_trigger": "конфигурация CI не прочитана",
        "issues.first_response_median_h": "нет issues с комментариями или без ответа дольше недели",
        "issues.close_median_days": "за 180 дней не закрыто ни одной issue",
        "issues.backlog_trend": "за 90 дней не создано ни одной issue",
        "security.resolved_ratio_90d": "нет findings за 90 дней",
        "security.scan_fresh": "дата последнего скана неизвестна",
    }
    return reasons.get(metric_id, "нет данных")


def explain_formula(res: ScoreResult) -> str:
    if res.assessment:
        a = res.assessment
        if a["lower"] is None:
            return "Пустой репозиторий не оценивается."
        return (f"Диапазон по доступным доказательствам: {a['lower']}–{a['upper']} из 100. "
                "Неизвестные значения дают диапазон [0, 1], их вес не передаётся известным. "
                "Только подтверждённо неприменимые показатели исключаются из знаменателя. "
                f"Взвешенный охват: {res.confidence:.0%}. "
                + (f"Рейтинговый Score — подтверждённая нижняя граница {res.total}. " if a["eligible"]
                   else "Общий Score и место в рейтинге не присваиваются: " + "; ".join(a["reasons"]) + ". ")
                + "Это диапазон неопределённости данных, не статистический доверительный интервал и не вероятность безопасности.")
    avail = [c for c in res.categories.values() if c.status == "ok"]
    if not avail or res.total is None:
        missing = [c.title for c in res.categories.values() if c.status != "ok"]
        return "Score не рассчитан: нет данных по категориям " + ", ".join(missing) + "."
    denom = int(sum(c.weight for c in avail))
    terms = " + ".join(f"{c.score}×{int(c.weight)}" for c in avail)
    no_data = [c.title for c in res.categories.values() if c.status != "ok"]
    tail = f" Категории без данных ({', '.join(no_data)}) исключены из расчёта, их вес перераспределён." if no_data else ""
    return (f"Score = ({terms}) / {denom} = {res.total}. "
            f"Охват данных {res.confidence:.0%} — доля веса категорий, по которым есть данные.{tail}")
