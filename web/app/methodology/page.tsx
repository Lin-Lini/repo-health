import { MethodologyV2, type EvidenceMethodology } from "@/components/MethodologyV2";
import { API_BASE, CATEGORY_SHORT } from "@/lib/api";
import { ConfidenceExplorer } from "@/components/ConfidenceExplorer";

const SSR_BASE = process.env.API_INTERNAL_BASE || API_BASE;

export const dynamic = "force-dynamic";

interface MethodologyDoc {
  aggregation?: string;
  version: string;
  min_category_coverage: number;
  max_security_scan_age_days: number;
  max_ci_run_age_days: number;
  categories: Record<string, { weight: number; title: string; short: string }>;
  metrics: { id: string; category: string; weight: number; title: string; unit?: string; normalize: Record<string, unknown> }[];
  gates: { id: string; category: string; cap: number; title: string }[];
  modifiers: { id: string; category: string; title: string }[];
}

function normText(spec: Record<string, unknown>): string {
  const fn = spec.fn as string;
  if (fn === "linear") return `линейно: ${spec.lo} → 0, ${spec.hi} → 1`;
  if (fn === "log_saturate") return `1 − exp(−x/${spec.k}) — убывающая отдача`;
  if (fn === "recency") return `exp(−дни/${spec.tau}) — свежесть`;
  if (fn === "ratio") return "доля 0..1";
  if (fn === "bool") return "да → 1, нет → 0";
  if (fn === "steps") return `ступени: ${(spec.steps as [number, number][]).map(([t, v]) => `≥${t} → ${v}`).join(", ")}`;
  return fn;
}

function metricCountText(count: number): string {
  const lastTwo = count % 100;
  const last = count % 10;
  const ending = lastTwo >= 11 && lastTwo <= 14 ? "метрик" : last === 1 ? "метрика" : last >= 2 && last <= 4 ? "метрики" : "метрик";
  return `${count} ${ending}`;
}

export default async function MethodologyPage() {
  const res = await fetch(`${SSR_BASE}/api/v1/methodology`, { cache: "no-store" }).catch(() => null);
  if (!res || !res.ok) {
    return <p className="text-muted">Методика недоступна: сервис API не отвечает.</p>;
  }
  const { methodology: m } = (await res.json()) as { methodology: MethodologyDoc };
  if (m.aggregation === "evidence_bounds") return <MethodologyV2 m={m as unknown as EvidenceMethodology} />;
  const categories = Object.entries(m.categories).map(([id, category]) => ({ id, ...category }));

  return (
    <div className="method-page mx-auto max-w-[1050px] space-y-6">
      <header className="method-hero relative overflow-hidden rounded-[22px] border border-line px-5 py-7 sm:px-8 sm:py-9">
        <div className="relative z-10 max-w-[680px]">
          <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-accent">Как устроена оценка</span>
          <h1 className="mt-3 text-[28px] font-semibold tracking-tight sm:text-[36px]">Что показывает Repo Health Score</h1>
          <p className="mt-3 text-[15px] leading-relaxed text-muted">
            Score описывает состояние репозитория по доступным признакам. Рядом мы показываем охват данных: насколько широко удалось применить методику к этому проекту.
          </p>
          <div className="mt-5 flex flex-wrap gap-2 text-[12px]">
            <a href="#how-score-works" className="btn">Как считаем Score ↓</a>
            <a href="#confidence" className="btn">Что значит охват данных ↓</a>
          </div>
        </div>
        <div className="method-hero-orbit" aria-hidden="true"><span /><span /><span /></div>
      </header>

      <section id="how-score-works" className="scroll-mt-20">
        <div className="mb-3">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">01 / Score</span>
          <h2 className="mt-1 text-[20px] font-semibold tracking-tight">От наблюдений к оценке</h2>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {[
            { number: "01", title: "Собираем факты", body: "Читаем доступные данные SourceCraft: код, активность, документацию, CI, задачи и безопасность." },
            { number: "02", title: "Оцениваем категории", body: `Нормализуем метрики и собираем балл категории от 0 до 100. Категория участвует, если доступно не менее ${Math.round(m.min_category_coverage * 100)}% веса её метрик.` },
            { number: "03", title: "Считаем Score", body: "Берём взвешенное среднее оценённых категорий. Категория без данных не превращается в ноль." },
          ].map((step) => (
            <div key={step.number} className="card method-step p-5">
              <span className="method-step-number">{step.number}</span>
              <h3 className="mt-5 text-[15px] font-semibold">{step.title}</h3>
              <p className="mt-2 text-[13px] leading-relaxed text-muted">{step.body}</p>
            </div>
          ))}
        </div>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <div className="method-formula-card">
            <div className="method-formula-eyebrow">Качество по доступным данным</div>
            <h3 className="mt-1 text-[16px] font-semibold">Формула Score</h3>
            <div className="method-equation" role="img" aria-label="Score равен сумме произведений веса и балла по оценённым категориям, делённой на сумму весов этих категорий">
              <span className="method-equation-name" aria-hidden="true">Score</span>
              <span className="method-equation-equals" aria-hidden="true">=</span>
              <span className="method-fraction" aria-hidden="true">
                <span>Σ (вес × балл)</span>
                <span>Σ весов оценённых категорий</span>
              </span>
            </div>
            <p className="text-[12px] leading-relaxed text-muted">Считаем категории, для которых хватило данных. Если таких нет, Score не показываем.</p>
          </div>
          <div className="method-formula-card">
            <div className="method-formula-eyebrow">Охват методики</div>
            <h3 className="mt-1 text-[16px] font-semibold">Формула охвата данных</h3>
            <div className="method-equation" role="img" aria-label="Охват данных равен сумме весов оценённых категорий, делённой на сумму весов всех категорий, умноженной на 100 процентов">
              <span className="method-equation-name" aria-hidden="true">D</span>
              <span className="method-equation-equals" aria-hidden="true">=</span>
              <span className="method-fraction" aria-hidden="true">
                <span>Σ весов оценённых категорий</span>
                <span>Σ весов всех категорий</span>
              </span>
              <span className="method-equation-unit" aria-hidden="true">× 100%</span>
            </div>
            <p className="text-[12px] leading-relaxed text-muted">D показывает, какая часть категорий методики вошла в расчёт Score.</p>
          </div>
        </div>
      </section>

      <section id="confidence" className="card scroll-mt-20 p-5 sm:p-7">
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">02 / Охват данных</span>
        <h2 className="mt-1 text-[21px] font-semibold tracking-tight">Сколько методики удалось применить</h2>
        <p className="mt-2 max-w-[750px] text-[14px] leading-relaxed text-muted">
          Охват данных — доля суммарного веса категорий, для которых хватило данных. Например, если оценены код (21%), активность (18%) и документация (17%), показатель равен 56%.
        </p>
        <div className="my-5 rounded-xl border border-accent/25 bg-accent-soft px-4 py-3 text-[13px] leading-relaxed">
          <strong>Как читать:</strong> при охвате 56% Score рассчитан по категориям с общим весом 56%. По остальным категориям данных не хватило, и они не повлияли на результат. Чем ниже охват, тем меньше сторон проекта удалось оценить.
        </div>
        <ConfidenceExplorer categories={categories.map(({ id, title, weight }) => ({ id, title, weight }))} />
        <p className="mt-4 text-[12.5px] leading-relaxed text-muted">
          Сравнивайте Score внимательнее, если охват данных у проектов сильно различается: оценки могут опираться на разные наборы категорий.
        </p>
      </section>

      <section className="grid gap-3 md:grid-cols-2">
        <div className="card method-step p-5">
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Нет данных</div>
          <h2 className="mt-2 text-[16px] font-semibold">Мы не знаем, есть ли признак</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">Неизвестная метрика не получает ноль. Если данных по категории недостаточно, её исключаем из Score — и охват данных снижается.</p>
        </div>
        <div className="card method-step p-5">
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Подтверждённое отсутствие</div>
          <h2 className="mt-2 text-[16px] font-semibold">Мы знаем, что признака нет</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">Подтверждённый факт может дать ноль. Например, если полное дерево репозитория доказывает отсутствие SourceCraft CI, категория CI оценивается в 0.</p>
        </div>
      </section>

      <section className="card p-5 sm:p-7">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">03 / Веса</span>
            <h2 className="mt-1 text-[20px] font-semibold tracking-tight">Из чего складывается Score</h2>
          </div>
          <span className="text-[12px] text-muted">При наличии данных по всем категориям</span>
        </div>
        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          {categories.map((c) => (
            <div key={c.id} className="method-weight-row">
              <div className="flex items-baseline justify-between gap-3 text-[13px]"><span className="font-medium">{c.title}</span><span className="font-semibold tabular-nums">{c.weight}%</span></div>
              <div className="mt-2 h-1.5 rounded-full bg-surface-3"><div className="h-full rounded-full bg-accent" style={{ width: `${c.weight * 4}%` }} /></div>
              <div className="mt-1.5 text-[11px] text-muted">{metricCountText(m.metrics.filter((x) => x.category === c.id).length)}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="card p-5 sm:p-7">
        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">Подробности</div>
        <h2 className="mt-1 text-[20px] font-semibold tracking-tight">Правила расчёта</h2>
        <p className="mt-2 text-[13px] text-muted">Здесь можно проверить метрики, ограничения и точные формулы методики.</p>

        <details className="method-details mt-5">
          <summary>Точные формулы</summary>
          <div className="method-details-body">
            <div className="method-rule-metric">
              <div>
                <span className="method-formula-eyebrow">Входные данные</span>
                <div className="mt-1 font-semibold text-ink">Каждая доступная метрика получает значение от 0 до 1</div>
                <p className="mt-1 text-[12.5px] text-muted">Неизвестное значение помечаем «нет данных» — оно не становится нулём.</p>
              </div>
              <span className="method-rule-metric-value" aria-label="Значение метрики от нуля до единицы">0 ≤ m<sub>i</sub> ≤ 1</span>
            </div>

            <div className="method-rule-grid mt-3">
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">01 / Балл категории</div>
                <div className="method-rule-equation" role="img" aria-label="Базовый балл категории равен 100, умноженным на сумму произведений веса и значения доступных метрик, делённую на сумму весов доступных метрик">
                  <span className="method-rule-symbol" aria-hidden="true">S<sub>c</sub><sup>0</sup></span><span aria-hidden="true">= 100 ×</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ (w<sub>i</sub> · m<sub>i</sub>)</span><span>Σ w<sub>i</sub> доступных</span></span>
                </div>
                <p>Это базовый балл. После поправок и ограничений получаем итоговый S<sub>c</sub>.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">02 / Достаточность данных</div>
                <div className="method-rule-equation" role="img" aria-label={`Доля веса доступных метрик категории равна сумме их весов, делённой на сумму весов всех метрик категории. Порог участия — ${Math.round(m.min_category_coverage * 100)} процентов`}>
                  <span className="method-rule-symbol" aria-hidden="true">cov<sub>c</sub></span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ w<sub>i</sub> доступных</span><span>Σ w<sub>i</sub> всех</span></span>
                </div>
                <p><span className="method-rule-threshold">Порог участия: ≥ {Math.round(m.min_category_coverage * 100)}%.</span> При меньшем охвате категория получает статус «нет данных». Доказанное отсутствие CI — отдельное исключение.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">03 / Общий Score</div>
                <div className="method-rule-equation" role="img" aria-label="Score равен сумме произведений веса категории и её итогового балла, делённой на сумму весов оценённых категорий">
                  <span className="method-rule-symbol" aria-hidden="true">Score</span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ (W<sub>c</sub> · S<sub>c</sub>)</span><span>Σ W<sub>c</sub> оценённых</span></span>
                </div>
                <p>В расчёте участвуют только оценённые категории. Их итоговый балл — от 0 до 100.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">04 / Охват данных</div>
                <div className="method-rule-equation" role="img" aria-label="Охват данных равен сумме весов оценённых категорий, делённой на сумму весов всех категорий, умноженной на 100 процентов">
                  <span className="method-rule-symbol" aria-hidden="true">D</span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ W<sub>c</sub> оценённых</span><span>Σ W<sub>c</sub> всех</span></span>
                  <span className="method-rule-threshold" aria-hidden="true">× 100%</span>
                </div>
                <p>Показатель говорит, какая часть категорий методики участвовала в расчёте.</p>
              </div>
            </div>
            <div className="method-rule-cap">
              <span className="method-formula-eyebrow">Когда срабатывает ограничение</span>
              <span className="method-rule-cap-equation" role="img" aria-label="Итоговый балл категории не превышает установленный предел: берётся минимум из балла после поправок и предела">
                S<sub>c</sub> = min(балл после поправок, предел)
              </span>
            </div>
            <div className="method-rule-footnote">
              <span><b>m<sub>i</sub></b> — значение метрики</span>
              <span><b>w<sub>i</sub></b> — вес метрики</span>
              <span><b>S<sub>c</sub><sup>0</sup></b> — базовый балл</span>
              <span><b>S<sub>c</sub></b> — итоговый балл</span>
              <span><b>W<sub>c</sub></b> — вес категории</span>
              <span><b>D</b> — охват данных</span>
            </div>
          </div>
        </details>

        {categories.map((c) => (
          <details key={c.id} className="method-details">
            <summary>{c.title} <span className="text-muted text-[12px]">{c.weight}% веса · {metricCountText(m.metrics.filter((x) => x.category === c.id).length)}</span></summary>
            <div className="overflow-x-auto">
              <table className="tbl min-w-[600px]">
                <thead><tr><th>Метрика</th><th>Единица</th><th className="num">Вес</th><th>Нормализация</th></tr></thead>
                <tbody>{m.metrics.filter((x) => x.category === c.id).map((x) => (
                  <tr key={x.id}>
                    <td>{x.title}<div className="text-[11.5px] text-muted font-mono">{x.id}</div></td>
                    <td className="text-muted">{x.unit || "—"}</td>
                    <td className="num">{x.weight}</td>
                    <td className="text-muted">{normText(x.normalize)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </details>
        ))}

        <details className="method-details">
          <summary>Ограничения и исключения</summary>
          <div className="method-details-body space-y-4 text-[13px] leading-relaxed">
            <p>Жёсткий предел применяем только к подтверждённой существенной проблеме. Другие недостатки снижают балл через метрики и появляются в рекомендациях без дополнительного ограничения.</p>
            <ul className="list-disc space-y-1 pl-5">{m.gates.map((g) => <li key={g.id}>{g.title} · {CATEGORY_SHORT[g.category] ?? g.category}: не выше {g.cap}</li>)}</ul>
            <p>Отсутствие LICENSE влияет на документацию только у открытых репозиториев. Короткий README можно улучшить по рекомендации; предел срабатывает, лишь когда README нет совсем.</p>
            <p>При доказанном отсутствии SourceCraft CI категория получает 0 даже без истории запусков. Недоступные метрики запусков остаются помечены как «нет данных».</p>
            <p>Прогоны CI старше {m.max_ci_run_age_days} дней и загруженные результаты сканирования старше {m.max_security_scan_age_days} дней не подтверждают текущее состояние. Дату загрузки отчёта не принимаем за дату сканирования.</p>
            <p>Комментарии AppSec в PR не раскрывают статус и критичность уязвимостей, поэтому не участвуют в оценке безопасности. Пустой репозиторий не оценивается.</p>
            <p>Ожидаемый эффект рекомендации показываем, только если после симуляции набор оценённых категорий не изменился.</p>
          </div>
        </details>

        <details className="method-details">
          <summary>Защита от накрутки</summary>
          <div className="method-details-body text-[13px] leading-relaxed">
            <ul className="list-disc space-y-2 pl-5">
              <li>Пустые и merge-коммиты, а также залпы более 20 коммитов автора за 10 минут не считаются осмысленной работой.</li>
              <li>Коммиты ботов исключаются из числа авторов и из bus factor.</li>
              <li>Счётчики нормализуются логарифмически: тысяча коммитов не даёт преимущества перед сотней.</li>
              {m.modifiers.map((mod) => <li key={mod.id}>{mod.title} — оценка активности умножается на индекс подлинности.</li>)}
              <li>Оценки сообщества не влияют на Score, повторный анализ ограничен по частоте.</li>
            </ul>
          </div>
        </details>
      </section>

      <section className="card p-5 sm:p-6">
        <h2 className="text-[17px] font-semibold">Для агентов и автоматизации</h2>
        <p className="text-muted text-[13px] leading-relaxed mt-2 max-w-[760px]">
          MCP-сервер по пути <code className="font-mono text-ink">/mcp</code> открывает агентам только сохранённые публичные оценки, факты, рекомендации, историю и what-if. Он не запускает анализ и не меняет репозитории.
        </p>
        <p className="text-muted text-[12px] mt-2">Подключите MCP-клиент к адресу этого сайта с окончанием <code className="font-mono">/mcp</code>.</p>
      </section>

      <p className="text-muted text-[12px] pb-5">
        Методика {m.version} · Полное описание: <a className="link" href={`${API_BASE}/api/v1/methodology`}>JSON</a> · <a className="link" href={`${API_BASE}/api/v1/methodology.md`}>Markdown</a>
      </p>
    </div>
  );
}
