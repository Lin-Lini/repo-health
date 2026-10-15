import { API_BASE, CATEGORY_SHORT } from "@/lib/api";
import { ConfidenceExplorer } from "@/components/ConfidenceExplorer";

const SSR_BASE = process.env.API_INTERNAL_BASE || API_BASE;

export const dynamic = "force-dynamic";

interface MethodologyDoc {
  version: string;
  min_category_coverage: number;
  min_overall_coverage: number;
  low_confidence_categories: number;
  required_categories: string[];
  min_sample_size: number;
  global_gates: { id: string; cap: number; title: string }[];
  max_security_scan_age_days: number;
  max_ci_run_age_days: number;
  max_ranking_snapshot_age_days: number;
  categories: Record<string, { weight: number; title: string; short: string }>;
  metrics: { id: string; category: string; weight: number; title: string; unit?: string; normalize: Record<string, unknown> }[];
  gates: { id: string; category: string; cap: number; title: string }[];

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
  const categories = Object.entries(m.categories).map(([id, category]) => ({ id, ...category }));

  return (
    <div className="method-page mx-auto max-w-[1050px] space-y-6">
      <header className="method-hero relative overflow-hidden rounded-[22px] border border-line px-5 py-7 sm:px-8 sm:py-9">
        <div className="relative z-10 max-w-[680px]">
          <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-accent">Как устроена оценка</span>
          <h1 className="mt-3 text-[28px] font-semibold tracking-tight sm:text-[36px]">Что показывает Repo Health Score</h1>
          <p className="mt-3 text-[15px] leading-relaxed text-muted">
            Score отражает наблюдаемые практики сопровождения и находки безопасности на дату анализа. Он помогает сравнивать проверенные признаки, но не измеряет качество продукта, достаточность тестов или вероятность отсутствия ошибок.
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
            { number: "02", title: "Оцениваем категории", body: `Нормализуем метрики и определяем границы оценки от 0 до 100. Балл категории доступен, если известно не менее ${Math.round(m.min_category_coverage * 100)}% веса её метрик.` },
            { number: "03", title: "Считаем Score", body: "Объединяем подтверждённые баллы с фиксированными весами. Неизвестные проверки расширяют диапазон возможной оценки." },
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
            <div className="method-formula-eyebrow">Подтверждённые результаты</div>
            <h3 className="mt-1 text-[16px] font-semibold">Формула Score</h3>
            <div className="method-equation" role="img" aria-label="Score до ограничений риска равен сумме произведений веса категории и её подтверждённого балла, делённой на сумму весов применимых категорий">
              <span className="method-equation-name" aria-hidden="true">Score</span>
              <span className="method-equation-equals" aria-hidden="true">=</span>
              <span className="method-fraction" aria-hidden="true">
                <span>Σ (вес × подтверждённый балл)</span>
                <span>Σ весов применимых категорий</span>
              </span>
            </div>
            <p className="text-[12px] leading-relaxed text-muted">Score — нижняя граница оценки с учётом ограничений риска. Если данных недостаточно, общий балл не показываем.</p>
          </div>
          <div className="method-formula-card">
            <div className="method-formula-eyebrow">Охват методики</div>
            <h3 className="mt-1 text-[16px] font-semibold">Формула охвата данных</h3>
            <div className="method-equation" role="img" aria-label="Охват данных равен сумме произведений веса категории и доли её известных проверок, делённой на сумму весов применимых категорий, умноженной на 100 процентов">
              <span className="method-equation-name" aria-hidden="true">D</span>
              <span className="method-equation-equals" aria-hidden="true">=</span>
              <span className="method-fraction" aria-hidden="true">
                <span>Σ (вес × охват категории)</span>
                <span>Σ весов применимых категорий</span>
              </span>
              <span className="method-equation-unit" aria-hidden="true">× 100%</span>
            </div>
            <p className="text-[12px] leading-relaxed text-muted">D показывает долю веса применимых проверок с известным результатом.</p>
          </div>
        </div>
      </section>

      <section id="confidence" className="card scroll-mt-20 p-5 sm:p-7">
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">02 / Охват данных</span>
        <h2 className="mt-1 text-[21px] font-semibold tracking-tight">Сколько методики удалось применить</h2>
        <p className="mt-2 max-w-[750px] text-[14px] leading-relaxed text-muted">
          Охват данных учитывает доступность каждой проверки внутри категории. Например, при полном наборе данных только о коде (20%), активности (10%) и документации (15%) охват составит 45%, если все категории применимы.
        </p>
        <div className="my-5 rounded-xl border border-accent/25 bg-accent-soft px-4 py-3 text-[13px] leading-relaxed">
          <strong>Как читать:</strong> общий балл доступен при охвате от {Math.round(m.min_overall_coverage * 100)}%, не менее {m.low_confidence_categories} оценённых категориях и достаточных данных по обязательным категориям: {m.required_categories.map((id) => m.categories[id].title).join(", ")}.
        </div>
        <ConfidenceExplorer categories={categories.map(({ id, title, weight }) => ({ id, title, weight }))} />
        <p className="mt-4 text-[12.5px] leading-relaxed text-muted">
          В примере выбранная категория считается полностью проверенной. В реальном проекте её охват может быть частичным. Сравнивайте проекты с сопоставимыми данными и одной версией методики. В текущий рейтинг входят снимки не старше {m.max_ranking_snapshot_age_days} дней; повторный расчёт не обновляет дату наблюдений.
        </p>
      </section>

      <section className="grid gap-3 md:grid-cols-2">
        <div className="card method-step p-5">
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Нет данных</div>
          <h2 className="mt-2 text-[16px] font-semibold">Мы не знаем, есть ли признак</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">Для неизвестной метрики допустим диапазон от 0 до 1, её вес сохраняется. Если безопасность проверена не полностью, нижняя граница также учитывает возможное ограничение при обнаружении серьёзной находки.</p>
        </div>
        <div className="card method-step p-5">
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Подтверждённое отсутствие</div>
          <h2 className="mt-2 text-[16px] font-semibold">Мы знаем, что признака нет</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">Подтверждённое отсутствие признака даёт ноль соответствующей метрике. Например, отсутствие CI-конфигурации снижает её балл, а успешность запусков без истории остаётся неизвестной.</p>
        </div>
      </section>

      <section className="card p-5 sm:p-7">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">03 / Веса</span>
            <h2 className="mt-1 text-[20px] font-semibold tracking-tight">Из чего складывается Score</h2>
          </div>
          <span className="text-[12px] text-muted">Для применимых категорий</span>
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
                <p className="mt-1 text-[12.5px] text-muted">Неизвестное значение задаёт диапазон [0; 1]. Подтверждённо неприменимые проверки исключаем из расчёта с указанием причины.</p>
              </div>
              <span className="method-rule-metric-value" aria-label="Значение метрики от нуля до единицы">0 ≤ m<sub>i</sub> ≤ 1</span>
            </div>

            <div className="method-rule-grid mt-3">
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">01 / Балл категории</div>
                <div className="method-rule-equation" role="img" aria-label="Подтверждённый балл категории равен 100, умноженным на сумму произведений веса и значения известных метрик, делённую на сумму весов применимых метрик">
                  <span className="method-rule-symbol" aria-hidden="true">S<sub>c</sub><sup>0</sup></span><span aria-hidden="true">= 100 ×</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ (w<sub>i</sub> · m<sub>i</sub>)</span><span>Σ w<sub>i</sub> применимых</span></span>
                </div>
                <p>Суммируем только известные значения. Верхняя граница равна этому баллу плюс 100 × доля веса неизвестных проверок. Обе границы учитывают ограничения категории.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">02 / Достаточность данных</div>
                <div className="method-rule-equation" role="img" aria-label={`Доля веса известных метрик категории равна сумме их весов, делённой на сумму весов применимых метрик категории. Порог оценки — ${Math.round(m.min_category_coverage * 100)} процентов`}>
                  <span className="method-rule-symbol" aria-hidden="true">cov<sub>c</sub></span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ w<sub>i</sub> доступных</span><span>Σ w<sub>i</sub> применимых</span></span>
                </div>
                <p><span className="method-rule-threshold">Порог оценки: ≥ {Math.round(m.min_category_coverage * 100)}%.</span> При меньшем охвате балл категории недоступен. Её вес и границы сохраняются в общем расчёте.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">03 / Общий Score</div>
                <div className="method-rule-equation" role="img" aria-label="Score до ограничений риска равен сумме произведений веса и нижней границы категории, делённой на сумму весов применимых категорий">
                  <span className="method-rule-symbol" aria-hidden="true">Score</span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ (W<sub>c</sub> · S<sub>c</sub>)</span><span>Σ W<sub>c</sub> применимых</span></span>
                </div>
                <p>S<sub>c</sub> — нижняя граница категории после её ограничений. Верхняя граница общего результата считается аналогично. Ограничение критического риска применяется к обеим границам.</p>
              </div>
              <div className="method-rule-card">
                <div className="method-formula-eyebrow">04 / Охват данных</div>
                <div className="method-rule-equation" role="img" aria-label="Охват данных равен сумме произведений веса категории и доли её известных проверок, делённой на сумму весов применимых категорий, умноженной на 100 процентов">
                  <span className="method-rule-symbol" aria-hidden="true">D</span><span aria-hidden="true">=</span>
                  <span className="method-fraction" aria-hidden="true"><span>Σ (W<sub>c</sub> · cov<sub>c</sub>)</span><span>Σ W<sub>c</sub> применимых</span></span>
                  <span className="method-rule-threshold" aria-hidden="true">× 100%</span>
                </div>
                <p>cov — доля веса известных проверок внутри категории. Охват описывает полноту данных, а не вероятность правильности оценки.</p>
              </div>
            </div>
            <div className="method-rule-cap">
              <span className="method-formula-eyebrow">Когда срабатывает ограничение</span>
              <span className="method-rule-cap-equation" role="img" aria-label="Итоговая оценка не превышает установленный предел: берётся минимум из расчётного балла и предела риска">
                Score = min(расчётный балл, предел риска)
              </span>
            </div>
            <div className="method-rule-footnote">
              <span><b>m<sub>i</sub></b> — значение метрики</span>
              <span><b>w<sub>i</sub></b> — вес метрики</span>
              <span><b>S<sub>c</sub><sup>0</sup></b> — подтверждённый балл</span>
              <span><b>S<sub>c</sub></b> — нижняя граница категории</span>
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
            <p>Жёсткий предел применяем к подтверждённым открытым находкам AppSec: High — до 69, Critical — до 39, секрет высокой критичности — до 29. Это приоритеты методики, а не вероятность эксплуатации. Другие недостатки снижают балл через метрики и появляются в рекомендациях без дополнительного ограничения.</p>
            <ul className="list-disc space-y-1 pl-5">{m.gates.map((g) => <li key={g.id}>{g.title} · {CATEGORY_SHORT[g.category] ?? g.category}: не выше {g.cap}</li>)}{m.global_gates.map((g) => <li key={g.id}>{g.title} · общий Score: не выше {g.cap}</li>)}</ul>
            <p>LICENSE оцениваем у открытых репозиториев. В README учитываем описание, использование и запуск с содержимым. Пустые заголовки и заголовки внутри примеров кода не засчитываем; раздел использования не заменяет описание проекта.</p>
            <p>Для долей успешных запусков CI и работы с issues требуется не менее {m.min_sample_size} наблюдений. Ответ в issue учитывается в пределах семи дней; полнота списка и комментариев должна быть подтверждена.</p>
            <p>Прогоны CI учитываем за {m.max_ci_run_age_days} дней по всем доступным веткам. Успешность этой выборки не доказывает работоспособность основной ветки, а ошибка в PR может означать сработавшую проверку. Для безопасности нужен завершённый скан SourceCraft AppSec текущего коммита не старше {m.max_security_scan_age_days} дней и полный список открытых находок. Пользовательская выгрузка не подтверждает происхождение скана. Отсутствие находок относится к выполненным проверкам и не гарантирует отсутствие уязвимостей.</p>
            <p>Комментарии AppSec в PR не раскрывают статус и критичность уязвимостей, поэтому не участвуют в оценке безопасности. Пустой репозиторий не оценивается.</p>
            <p>Ожидаемый эффект рекомендации показываем, только если после симуляции сохраняются доступность проверок и сопоставимость оценки. Результат сбора недостающих данных заранее неизвестен.</p>
          </div>
        </details>

        <details className="method-details">
          <summary>Защита от накрутки</summary>
          <div className="method-details-body text-[13px] leading-relaxed">
            <ul className="list-disc space-y-2 pl-5">
              <li>Количество коммитов, авторов и релизов не приносит баллы. Свежесть сопровождения определяется последним коммитом с изменением файлов; пустые коммиты не учитываются.</li>
              <li>Учитываем найденные объявления тестов. Комментарии и вспомогательные файлы в tests не дают баллов; неподдерживаемый формат оставляем неизвестным. Наличие объявления не измеряет покрытие, успешность выполнения или качество тестов.</li>
              <li>Длина README, повторение заголовков и объём тестовых файлов не увеличивают оценку.</li>
              <li>В выборке CI каждый датированный завершённый запуск учитывается один раз; противоречивые дубликаты исключаем. Для ответа в issue исключаем автора и распознанных ботов.</li>
              <li>Рейтинг включает оценки одной действующей версии методики. Одинаковые баллы делят место; оценки сообщества не влияют на Score или позицию. Повторный анализ ограничен по частоте.</li>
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
