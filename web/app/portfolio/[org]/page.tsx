import Link from "next/link";
import { api, CATEGORY_SHORT, formatDate, scoreColor } from "@/lib/api";
import { Sparkline } from "@/components/Sparkline";

export const dynamic = "force-dynamic";

export default async function PortfolioPage({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const data = await api.portfolio(org).catch(() => null);
  if (!data) return <div className="card p-6"><h1 className="text-xl font-semibold">Портфель недоступен</h1><p className="text-muted mt-2">Организация не найдена среди открытых проектов или данные временно недоступны.</p><Link href="/" className="btn mt-4">К каталогу</Link></div>;
  const sameVersion = data.methodology_versions.length <= 1;
  return <div className="space-y-5">
    <div className="card p-5 md:p-6">
      <Link href="/" className="text-accent text-sm hover:underline">← Каталог</Link>
      <div className="flex flex-wrap justify-between gap-3 mt-3">
        <div><div className="text-xs text-accent">Портфель организации</div><h1 className="text-2xl font-semibold mt-1 break-all">{data.org}</h1>
          <p className="text-muted text-sm mt-1">Здоровье открытых репозиториев SourceCraft в одном месте.</p></div>
        <div className="text-right"><div className="text-3xl font-bold tabular-nums" style={{ color: scoreColor(data.average_score) }}>{data.average_score ?? "—"}</div><div className="text-xs text-muted">средний Score</div></div>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mt-5 pt-4 border-t border-line">
        <div><div className="text-xl font-semibold tabular-nums">{data.repositories}</div><div className="text-xs text-muted">открытых проектов</div></div>
        <div><div className="text-xl font-semibold tabular-nums">{data.scored}</div><div className="text-xs text-muted">с оценкой</div></div>
        <div><div className="text-xl font-semibold tabular-nums">{data.score_coverage_pct}%</div><div className="text-xs text-muted">охват оценкой</div></div>
      </div>
    </div>
    {data.alerts.length > 0 && <section className="card p-5 space-y-3 border-bad/40" aria-label="Подтверждённые ухудшения">
      <h2 className="text-lg font-semibold text-bad">Подтверждённое ухудшение · {data.alerts.length}</h2>
      <p className="text-sm text-muted">Score снизился минимум на 5 пунктов при изменении данных репозитория. Версия методики и набор оценённых категорий совпадают.</p>
      {data.alerts.map((repo) => <div key={repo.slug} className="border-t border-line pt-3 text-sm flex flex-wrap items-start justify-between gap-2">
        <div><Link className="link font-medium" href={`/repo/${repo.org}/${repo.slug}`}>{repo.full_name}</Link>
          <div className="text-muted mt-1">{repo.decline?.metric_changes.slice(0, 2).map((metric) => `${metric.title}: ${metric.before} → ${metric.after}`).join(" · ") || "Изменились измеренные категории"}</div></div>
        <div className="font-semibold text-bad tabular-nums">{repo.decline?.delta} Score</div>
      </div>)}
    </section>}
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="card p-5"><h2 className="text-lg font-semibold">История портфеля</h2>
        <p className="text-xs text-muted mt-1">Средний Score по последней известной оценке каждого проекта за 90 дней. Состав оценённых проектов меняется по мере анализа.</p>
        <div className="mt-5 overflow-x-auto"><Sparkline points={data.history} width={480} height={130} /></div>
        {data.history.length > 0 && <p className="text-xs text-muted mt-3">Последняя точка: {formatDate(data.history.at(-1)?.day)} · {data.history.at(-1)?.scored} проектов с оценкой.</p>}
        {!sameVersion && <p className="text-xs text-warn mt-2">Оценки рассчитаны разными версиями методики; изменение среднего не является доказанным изменением качества.</p>}
      </section>
      <section className="card p-5"><h2 className="text-lg font-semibold">Категории</h2><p className="text-xs text-muted mt-1">Среднее только по проектам, где категория оценена.</p>
        <div className="mt-4 space-y-3">{Object.entries(data.categories).map(([key, category]) => <div key={key} className="flex items-center justify-between gap-4 text-sm border-b border-line pb-2">
          <span>{CATEGORY_SHORT[key] ?? key} <span className="text-xs text-muted">· {category.scored}</span></span><strong className="tabular-nums" style={{ color: scoreColor(category.average) }}>{category.average}</strong>
        </div>)}</div>
      </section>
    </div>
    <section className="card p-5"><h2 className="text-lg font-semibold">Репозитории</h2>
      <div className="mt-4 divide-y divide-line">{data.repos.map((repo) => <Link key={repo.slug} href={`/repo/${repo.org}/${repo.slug}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md px-2 py-3 hover:bg-accent-soft hover:text-accent transition-colors duration-200 motion-reduce:transition-none">
        <span className="min-w-0 break-all">{repo.full_name}{repo.decline && <span className="text-xs text-bad ml-2">↓ подтверждённое снижение</span>}</span>
        <span className="flex items-center gap-3"><span className="text-xs text-muted">{repo.confidence == null ? "нет данных" : `охват ${Math.round(repo.confidence * 100)}%`}</span><strong className="tabular-nums" style={{ color: scoreColor(repo.total) }}>{repo.total ?? "—"}</strong></span>
      </Link>)}</div>
    </section>
  </div>;
}
