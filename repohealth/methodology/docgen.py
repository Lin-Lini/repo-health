"""Генерация документации методики из methodology.yaml и rules.yaml: один источник для расчёта, UI и документов."""
from __future__ import annotations

from pathlib import Path

from repohealth.methodology.engine import load_methodology
from repohealth.recommend.engine import load_rules


def _norm_text(spec: dict) -> str:
    fn = spec["fn"]
    if fn == "linear":
        return f"линейно: {spec['lo']} → 0, {spec['hi']} → 1"
    if fn == "log_saturate":
        return f"1 − exp(−x/{spec['k']})"
    if fn == "recency":
        return f"exp(−дни/{spec['tau']})"
    if fn == "ratio":
        return "как есть, 0..1"
    if fn == "bool":
        return "да → 1, нет → 0"
    if fn == "steps":
        return "ступени: " + ", ".join(f"≥{t} → {v}" for t, v in spec["steps"])
    return fn


def render_markdown() -> str:
    m = load_methodology()
    r = load_rules()
    out = [f"# Методика Repo Health Score (версия {m['version']})", "",
           "Документ сгенерирован из активных конфигураций расчёта и рекомендаций: `repohealth/methodology/methodology.yaml` и `repohealth/recommend/rules.yaml`.", "",
           "## Формула", "",
           "```",
           "metric_i ∈ [0,1] — нормализованное значение метрики или «нет данных»",
           "S_c^0    = 100 · Σ w_i·metric_i / Σ w_i     по доступным метрикам категории c",
           f"cov_c    = Σ w_i (доступных) / Σ w_i (всех); категория участвует при cov_c ≥ {m['min_category_coverage']} или доказанном отсутствии SourceCraft CI",
           "S_c      = min(S_c^0 × modifier, cap)      если сработали модификатор и ограничение",
           "Score    = Σ W_c·S_c / Σ W_c                по оценённым категориям; S_c уже в шкале 0..100",
           "confidence = Σ W_c (доступных) / Σ W_c (всех)",
           "```", "",
           f"Меньше {m['low_confidence_categories']} доступных категорий → пометка «низкая достоверность». Пустой репозиторий не оценивается.", "",
           "## Категории и веса", "", "| Категория | Вес |", "|---|---|"]
    out += [f"| {c['title']} | {c['weight']} |" for c in m["categories"].values()]
    out += ["", "## Метрики", ""]
    for cid, c in m["categories"].items():
        out += [f"### {c['title']} (вес {c['weight']})", "", "| Метрика | Единица | Вес | Нормализация |", "|---|---|---|---|"]
        out += [f"| {x['title']} (`{x['id']}`) | {x.get('unit', '')} | {x['weight']} | {_norm_text(x['normalize'])} |" for x in m["metrics"] if x["category"] == cid]
        out.append("")
    out += ["## Gates (жёсткие ограничения категории)", "", "| Условие | Категория | Потолок |", "|---|---|---|"]
    out += [f"| {g['title']} | {m['categories'][g['category']]['title']} | ≤ {g['cap']} |" for g in m.get("gates", [])]
    out += ["", "## Модификаторы (антинакрутка)", ""]
    out += [f"- **{x['title']}** — категория «{m['categories'][x['category']]['title']}» умножается на `{x['multiply_by_raw']}`, флаг `{x.get('flag', '')}`. Условие: `{x['when']}`." for x in m.get("modifiers", [])]
    out += ["", "## Правила «нет данных»", "",
            "- Метрика без данных исключается из расчёта, её вес перераспределяется на доступные метрики категории.",
            "- Категория с покрытием ниже порога получает статус «Нет данных» и не участвует в Score; достоверность (confidence) снижается.",
            "- Подтверждённое отсутствие признака оценивается только когда признак применим: LICENSE учитывается у открытых репозиториев, а у приватных исключается как неприменимая метрика.",
            "- Подтверждённое полным деревом отсутствие `.sourcecraft/ci.yaml` даёт CI/CD = 0 даже при закрытой истории запусков. Метрики запусков не выдумываются и остаются без данных.",
            f"- История CI старше {m['max_ci_run_age_days']} дней не описывает текущий CI и не запускает ограничение за пять неуспешных прогонов.",
            "- Ноль issues или PR в репозитории → соответствующие метрики «нет данных», а не плохой результат.",
            f"- Загруженный результат AppSec учитывается при подтверждённой дате сканирования не старше {m['max_security_scan_age_days']} дней. Время загрузки файла не считается датой скана. Открытые находки SourceCraft для текущего коммита учитываются и без даты скана; пустой или устаревший импорт не доказывает отсутствие уязвимостей.",
            "- Счётчик комментариев AppSec в PR не раскрывает статус и критичность finding и не входит в Score. SBOM без сведений об уязвимостях не завышает Security.",
            "", "## Рекомендации", "",
            "Каждое правило срабатывает по условию над метриками и ссылается на факты. **Ожидаемый эффект** вычисляется пересчётом what-if только если набор оценённых категорий не меняется. Если для исправления нужны ещё не полученные данные (например, прогоны нового CI), дельта не показывается. "
            f"Приоритет = вес критичности ({r['severity_weight']}) × max(эффект, 0.5) / трудоёмкость ({r['effort_weight']}); сработавшие gates всегда наверху.", "",
            "| Правило | Категория | Критичность | Условие |", "|---|---|---|---|"]
    out += [f"| {x['title'].replace('{', '').replace('}', '')} (`{x['id']}`) | {m['categories'][x['category']]['title']} | {x['severity']} | `{x['when']}` |" for x in r["rules"]]
    return "\n".join(out) + "\n"


def main(path: str = "docs/methodology.md") -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(render_markdown(), encoding="utf-8")
    print(f"written {path}")


if __name__ == "__main__":
    main()
