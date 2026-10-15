import { EvidenceExplorer } from "./EvidenceExplorer";

export interface EvidenceMethodology {
  version: string;
  min_overall_coverage: number;
  required_categories: string[];
  categories: Record<string, {weight: number; title: string}>;
  metrics: {id: string; category: string; title: string; weight: number; normalize: Record<string, unknown>}[];
}

export function MethodologyV2({ m }: {m: EvidenceMethodology}) {
  const categories = Object.entries(m.categories).map(([id,c]) => ({id,...c}));
  return <div className="mx-auto max-w-5xl space-y-6">
    <header className="card p-7 bg-surface-2">
      <div className="text-xs uppercase tracking-widest text-accent">Методика {m.version}</div>
      <h1 className="text-3xl font-semibold mt-3">Как рассчитывается Repo Health Score</h1>
      <p className="mt-4 text-muted leading-relaxed">Оценка объединяет проверки безопасности, инженерных практик, автоматизации, документации и сопровождения. Для каждого результата доступны исходные факты, охват проверок и рекомендации.</p>
    </header>
    <EvidenceExplorer categories={categories} required={m.required_categories} threshold={m.min_overall_coverage}/>
    <section className="card p-6 space-y-3">
      <h2 className="text-xl font-semibold">Как получается результат</h2>
      <p>Известная проверка даёт значение от 0 до 1. Неизвестная — диапазон от 0 до 1. Обе границы суммируются с одинаковыми фиксированными весами. Подтверждённо неприменимые проверки исключаются с объяснением причины.</p>
      <p className="font-mono text-sm bg-surface-2 p-3 rounded-lg">L = Σ(w × известное значение) / Σw; U = L + Σw неизвестных / Σw</p>
      <p className="text-sm text-muted">Сначала считаем внутри категории, затем между категориями; результат умножается на 100. Ограничения риска применяются к обеим границам. Диапазон отражает пробелы в наблюдениях, а не статистическую вероятность.</p>
      <p>Для общего рейтинга нужны охват ≥{Math.round(m.min_overall_coverage*100)}%, минимум три категории и не менее половины данных в безопасности, инженерных практиках и CI. Рейтинг использует нижнюю границу. При меньшем охвате остаются профиль, факты и рекомендации.</p>
      <p className="text-sm text-muted">Если диапазоны двух проектов пересекаются, имеющихся данных недостаточно, чтобы однозначно определить лучший результат.</p>
    </section>
    <div className="grid md:grid-cols-2 gap-4">{categories.map(c => <section key={c.id} className="card p-5">
      <h2 className="font-semibold">{c.title} · {c.weight}%</h2>
      <ul className="mt-3 space-y-2 text-sm text-muted">{m.metrics.filter(x=>x.category===c.id).map(x=><li key={x.id}>{x.title} <span className="text-xs">(вес внутри категории: {x.weight})</span></li>)}</ul>
    </section>)}</div>
    <section className="card p-6 space-y-3">
      <h2 className="text-xl font-semibold">Как учитывается контекст</h2>
      <p>Количество TODO, тестовых строк, коммитов и авторов показывается как контекст проекта. В Score входят обнаруженные тесты и конфигурация инструментов качества; наличие файлов не подтверждает выполнение проверок.</p>
      <p>Для долей CI и issues требуется не менее пяти наблюдений. CI включает завершённые PR-прогоны, но не дублирует их через merge-checks. Ответ на issue учитывается за фиксированные семь дней; неполный сбор комментариев не выдаётся за отсутствие ответа.</p>
      <p>Critical-находка ограничивает итог 49 баллами; секрет высокой критичности — 29. Хорошая документация не снимает эти ограничения.</p>
      <p className="text-sm text-muted">Одиночный автор не штрафуется. Спокойная поддержка не равна заброшенности: давность коммита имеет только 10% веса и требует прочтения контекста. Для зеркал и внешнего CI проверяйте upstream: этот сборщик описывает наблюдаемые данные SourceCraft.</p>
    </section>
    <section className="card p-6 text-sm text-muted space-y-2">
      <h2 className="text-lg font-semibold text-ink">Источники и принципы</h2>
      <p><a className="text-accent underline" href="https://www.microsoft.com/en-us/research/publication/the-space-of-developer-productivity-theres-more-to-it-than-you-think/">SPACE</a> — ограничения метрик активности; <a className="text-accent underline" href="https://dora.dev/guides/dora-metrics/">DORA</a> — контекст и результаты доставки; <a className="text-accent underline" href="https://www.chaoss.community/starter-project-health-metrics-model/">CHAOSS</a> — здоровье сообщества; <a className="text-accent underline" href="https://github.com/ossf/scorecard/blob/main/docs/checks.md">OpenSSF Scorecard</a> — проверяемые практики и ограничения автоматического обнаружения.</p>
      <p>Score описывает наблюдаемые практики и известные риски. Он не измеряет производительность разработчиков и не гарантирует отсутствие уязвимостей.</p>
    </section>
  </div>;
}
