import Link from "next/link";
import { notFound } from "next/navigation";
import { cookies } from "next/headers";
import { API_BASE, api, CATEGORY_SHORT, formatDate, relativeDays, scoreColor, type AnalysisChange, type Category, type Fact, type RepoView } from "@/lib/api";
import { NoDataIcon, ScoreRing } from "@/components/ScoreRing";
import { CategoryGrid } from "@/components/CategoryGrid";
import { Recommendations } from "@/components/WhatIf";
import { Tabs } from "@/components/Tabs";
import { AnalyzeButton } from "@/components/Analyze";
import { BadgeSnippet } from "@/components/BadgeSnippet";
import { Sparkline } from "@/components/Sparkline";
import { Delta } from "@/components/Delta";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ org: string; slug: string }> }) {
  const { org, slug } = await params;
  return { title: `${org}/${slug}` };
}

const COVERAGE_LABEL: Record<string, { text: string; tone: string }> = {
  ok: { text: "собрано", tone: "text-good" },
  partial: { text: "собрано частично", tone: "text-warn" },
  not_applicable: { text: "нет таких данных", tone: "text-muted" },
  access_restricted: { text: "нет доступа", tone: "text-muted" },
  unavailable: { text: "источник недоступен", tone: "text-bad" },
};
const SOURCE_LABEL: Record<string, string> = {
  issues: "Issues",
  pulls: "Pull requests",
  ci: "CI/CD",
  releases: "Релизы и теги",
  tree: "Дерево файлов",
  files: "Ключевые файлы",
  git: "История git",
  code: "Содержимое кода",
  security: "AppSec SourceCraft",
};

function fmtScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return (Math.round(value * 10) / 10).toString();
}

function ChangePanel({ change }: { change: AnalysisChange | null }) {
  if (!change) return null;
  const resolved = change.recommendation_changes.filter((item) => item.status === "no_longer_triggered");
  const unverifiable = change.recommendation_changes.filter((item) => item.status === "unverifiable");
  const added = change.recommendation_changes.filter((item) => item.status === "new");
  const stillOpen = change.recommendation_changes.filter((item) => item.status === "still_open").length;
  return (
    <section className="card p-4 sm:p-5 border-l-[3px] border-l-accent" aria-labelledby="change-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="change-heading" className="text-[16px] font-semibold">Что изменилось после нового анализа</h2>
          <p className="text-[12px] text-muted mt-1">{formatDate(change.from)} → {formatDate(change.to)} · {change.cause === "time" ? "факты не изменились; оценка изменилась из-за времени" : "одинаковая методика, новые данные"}</p>
        </div>
        {change.comparable && change.delta !== null ? (
          <div className="text-right tabular-nums">
            <span className="text-[20px] font-bold" style={{ color: scoreColor(change.after) }}>{fmtScore(change.before)} → {fmtScore(change.after)}</span>
            <span className="ml-2 text-[13px]"><Delta value={change.delta} /></span>
          </div>
        ) : <span className="pill bg-warn-soft text-warn border-warn/25">Score несопоставим: набор категорий изменился</span>}
      </div>
      <div className="mt-4 flex flex-wrap gap-2 text-[12px]">
        <span className="pill bg-surface-2 border-line text-muted">Охват данных: {change.coverage_before}% → {change.coverage_after}%</span>
        {change.category_changes.map((item) => (
          <span key={item.id} className="pill bg-surface-2 border-line text-muted">
            {CATEGORY_SHORT[item.id] ?? item.id}: {item.kind === "new_data" ? "появились данные" : item.kind === "lost_data" ? "данные недоступны" : <>{fmtScore(item.before)} → {fmtScore(item.after)} <Delta value={item.delta} /></>}
          </span>
        ))}
      </div>
      {change.metric_changes.length > 0 && (
        <details className="mt-4 group border-t border-line pt-3">
          <summary className="cursor-pointer text-[13px] font-medium text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">Какие показатели изменились <span aria-hidden="true" className="inline-block transition-transform group-open:rotate-90 motion-reduce:transition-none">›</span></summary>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2 text-[12.5px]">
            {change.metric_changes.map((item) => <li key={item.id} className="rounded-lg bg-surface-2 px-3 py-2">
              <span className="text-muted">{item.title}</span><br /><b>{item.before}</b> → <b>{item.after}</b>
            </li>)}
          </ul>
        </details>
      )}
      {(resolved.length > 0 || added.length > 0 || unverifiable.length > 0 || stillOpen > 0) && (
        <div className="mt-4 border-t border-line pt-3 text-[12.5px]">
          <div className="font-medium">Рекомендации после проверки</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {resolved.map((item) => <span key={item.rule_id} className="pill bg-good-soft text-good border-good/20">Больше не срабатывает: {item.title}</span>)}
            {added.map((item) => <span key={item.rule_id} className="pill bg-warn-soft text-warn border-warn/25">Новая: {item.title}</span>)}
            {unverifiable.map((item) => <span key={item.rule_id} className="pill bg-surface-2 border-line text-muted">Нет данных для проверки: {item.title}</span>)}
            {stillOpen > 0 && <span className="pill bg-surface-2 border-line text-muted">По-прежнему актуальны: {stillOpen}</span>}
          </div>
          {resolved.length > 0 && <p className="mt-2 text-muted">Рекомендация перестала срабатывать после анализа. Это не доказывает, что причина устранена навсегда.</p>}
        </div>
      )}
    </section>
  );
}

function MetricsTable({ category, facts }: { category: Category; facts: Fact[] }) {
  const ok = category.status === "ok";
  return (
    <div id={`metric-${category.id}`} className="card metric-detail overflow-hidden scroll-mt-24">
      <div className="px-4 py-3 bg-surface-2 border-b border-line flex items-baseline gap-2.5 flex-wrap">
        <span className="font-medium">{category.title}</span>
        <span className="tabular-nums font-semibold" style={{ color: scoreColor(ok ? category.score : null) }}>
          {ok ? `${category.score} / 100` : "нет данных"}
        </span>
        <span className="text-muted text-[12.5px]">вес {Math.round(category.weight)}%</span>
        {category.reason && <span className="text-muted text-[12.5px] ml-auto max-w-[540px] text-right">{category.reason}</span>}
      </div>
      <p className="sm:hidden px-4 py-2 text-[11px] text-muted border-b border-line">Проведите таблицу влево, чтобы увидеть вес и вклад →</p>
      <div className="overflow-x-auto" role="region" aria-label={`Расчёт категории ${category.title}`} tabIndex={0}>
      <table className="tbl min-w-[620px]">
        <thead>
          <tr>
            <th>Метрика</th>
            <th>Значение</th>
            <th className="num">Норм.</th>
            <th className="num">Вес</th>
            <th className="num">Вклад</th>
          </tr>
        </thead>
        <tbody>
          {category.metrics.map((mt) => (
            <tr key={mt.id} className={mt.has_data ? "" : "text-none"}>
              <td>{mt.title}</td>
              <td className={mt.has_data ? "font-medium" : ""}>
                {mt.has_data ? (() => {
                  const fact = facts.find((item) => mt.evidence.includes(item.key) && item.url.startsWith("https://sourcecraft.dev/"));
                  const derived = facts.find((item) => item.key === `metric.${mt.id}`);
                  return <>
                    {fact ? <a className="link" href={fact.url} target="_blank" rel="noreferrer"
                      title="Открыть источник в SourceCraft; сохранённые данные показаны ниже и могут отличаться от текущих">
                      {mt.raw_text} <span aria-hidden="true" className="text-[11px]">↗</span>
                    </a> : <span title="Для этого показателя нет проверенной ссылки на источник">{mt.raw_text}</span>}
                    {derived && typeof derived.value === "object" && derived.value !== null && (
                      <details className="text-[11px] text-muted mt-1 max-w-[340px]">
                        <summary className="cursor-pointer hover:text-foreground">Основание расчёта</summary>
                        <span>Сохранено на момент анализа. Список примеров может быть сокращён.</span>
                        <code className="block mt-1 break-words whitespace-pre-wrap">{JSON.stringify((derived.value as Record<string, unknown>).saved_inputs, null, 2)}</code>
                      </details>
                    )}
                  </>;
                })() : mt.raw_text}
              </td>
              <td className="num">
                {mt.has_data ? (
                  <span className="inline-flex items-center gap-1.5">
                    <span className="inline-block w-9 h-1.5 rounded-full bg-line overflow-hidden align-middle">
                      <span className="block h-full rounded-full" style={{ width: `${mt.norm_pct}%`, background: scoreColor(mt.norm_pct) }} />
                    </span>
                    {mt.norm_pct}%
                  </span>
                ) : (
                  "—"
                )}
              </td>
              <td className="num">{mt.weight}</td>
              <td className="num">{mt.contribution ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {category.gates.length > 0 && (
        <div className="px-4 py-2.5 text-[12.5px] text-muted border-t border-line">
          Ограничения: {category.gates.map((g) => `${g.title} → не выше ${g.cap}${g.applied ? " (применено)" : " (не повлияло)"}`).join("; ")}
        </div>
      )}
    </div>
  );
}

function FactValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span className="text-none">—</span>;
  if (typeof value === "boolean") return <>{value ? "да" : "нет"}</>;
  if (typeof value === "object") return <code className="text-[12px] font-mono break-all">{JSON.stringify(value)}</code>;
  return <>{String(value)}</>;
}

function sourceTime(section: unknown, key: string): string | null {
  if (!section || typeof section !== "object") return null;
  const value = (section as Record<string, unknown>)[key];
  return typeof value === "string" && !Number.isNaN(Date.parse(value)) ? value : null;
}

function FreshnessPanel({ snapshot }: { snapshot: RepoView["snapshot"] }) {
  if (!snapshot) return null;
  const scanAt = sourceTime(snapshot.sections.security, "last_scan_at");
  const ci = snapshot.sections.ci;
  const runs = ci && typeof ci === "object" ? (ci as Record<string, unknown>).runs : null;
  const completed = Array.isArray(runs) ? runs.map((run) => sourceTime(run, "finished_at")).filter((v): v is string => v !== null) : [];
  const lastCiAt = completed.length ? completed.sort((a, b) => Date.parse(b) - Date.parse(a))[0] : null;
  return (
    <div className="grid gap-2 sm:grid-cols-3" aria-label="Возраст исходных данных">
      {[
        { label: "Сбор сведений", at: snapshot.collected_at, empty: "—", note: "Дата получения данных сервисом" },
        { label: "Сканирование безопасности", at: scanAt, empty: "дата неизвестна", note: "Дата последнего скана, если доступна" },
        { label: "Завершённый запуск CI", at: lastCiAt, empty: "дата неизвестна", note: "Дата последнего доступного запуска" },
      ].map((item) => (
        <div key={item.label} className="card-flat p-3.5">
          <div className="text-[11.5px] text-muted">{item.label}</div>
          <div className="mt-1 font-semibold tabular-nums text-[13px]">{item.at ? formatDate(item.at) : item.empty}</div>
          <div className="mt-1 text-[11px] text-muted">{item.note}</div>
        </div>
      ))}
    </div>
  );
}

function StatusDot({ tone }: { tone: "good" | "warn" | "bad" | "none" }) {
  const color = tone === "good" ? "text-good" : tone === "warn" ? "text-warn" : tone === "bad" ? "text-bad" : "text-none";
  return <span className={`score-dot ${color} mt-[5px] shrink-0`} />;
}

function DecisionPanel({
  repo,
  score,
  categories,
  recommendations,
  org,
  slug,
}: {
  repo: RepoView["repository"];
  score: RepoView["score"];
  categories: Category[];
  recommendations: RepoView["recommendations"];
  org: string;
  slug: string;
}) {
  const known = categories.filter((c) => c.status === "ok" && c.score !== null);
  const weakest = [...known].sort((a, b) => (a.score ?? 101) - (b.score ?? 101))[0] ?? null;
  const missing = categories.filter((c) => c.status !== "ok" || c.score === null);
  const primary = recommendations[0] ?? null;
  const confidence = score ? Math.round(score.confidence * 100) : null;

  return (
    <section className="grid grid-cols-1 lg:grid-cols-[1.2fr_0.8fr] gap-4">
      <div className="card p-4">
        <div className="flex items-start gap-2.5">
          <StatusDot tone={primary ? (primary.severity === "high" || primary.severity === "critical" ? "bad" : "warn") : score ? "good" : "none"} />
          <div className="min-w-0">
            <div className="text-[12px] text-muted">Фокус</div>
            <h2 className="text-[16px] font-semibold mt-0.5">
              {primary ? primary.title : score ? "Приоритетных рекомендаций пока нет" : "Ожидает анализа"}
            </h2>
            <p className="text-muted text-[13px] mt-1.5">
              {primary ? primary.action : score ? missing.length > 0
                ? "По части категорий данных пока нет; они не учтены в оценке."
                : "Подробности по каждой категории доступны ниже." : "Анализ ещё не выполнен."}
            </p>
            {primary && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className="pill bg-warn-soft text-warn border-warn/25">{primary.severity_title}</span>
                <span className="pill bg-surface-2 border-line text-muted">{primary.effort_title}</span>
                {primary.expected_delta !== null && <span className="pill bg-good-soft text-good border-good/20">+{primary.expected_delta} к Score</span>}
              </div>
            )}
          </div>
        </div>
      </div>
      <div className="card p-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="text-[11.5px] text-muted">Слабая категория</div>
            <div className="font-semibold mt-0.5" style={{ color: scoreColor(weakest?.score) }}>
              {weakest ? `${weakest.title} · ${weakest.score}` : "—"}
            </div>
          </div>
          <div>
            <div className="text-[11.5px] text-muted" title="Доля веса категорий, для которых хватило данных; не вероятность точности Score">Охват данных</div>
            <div className="font-semibold mt-0.5">{confidence !== null ? `${confidence}%` : "—"}</div>
          </div>
          <div>
            <div className="text-[11.5px] text-muted">Нет данных</div>
            <div className="font-semibold mt-0.5">{missing.length ? missing.map((c) => CATEGORY_SHORT[c.id]).slice(0, 2).join(", ") : "нет"}</div>
          </div>
          <div>
            <div className="text-[11.5px] text-muted">Рекомендаций</div>
            <div className="font-semibold mt-0.5">{score ? recommendations.length : "—"}</div>
          </div>
        </div>
        <div className="mt-3 pt-3 border-t border-line flex flex-wrap gap-2">
          {repo.analysis_scope === "public" && <Link href={`/compare?repos=${repo.full_name}`} className="btn">
            Сравнить
          </Link>}
          <a href={`${API_BASE}/api/v1/repos/${org}/${slug}/report.md`} className="btn">
            Отчёт .md
          </a>
          <a href={repo.web_url} target="_blank" rel="noreferrer" className="btn">
            SourceCraft ↗
          </a>
        </div>
      </div>
    </section>
  );
}

export default async function RepoPage({ params }: { params: Promise<{ org: string; slug: string }> }) {
  const { org, slug } = await params;
  const sessionCookie = (await cookies()).get("repohealth_session")?.value;
  const view = await api.repo(org, slug, sessionCookie).catch(() => null);
  if (!view) notFound();
  const { repository: repo, score, categories, recommendations, snapshot, history } = view;
  const comparableHistory = score?.methodology_version
    ? history.filter((point) => point.methodology_version === score.methodology_version)
    : history;
  const movement = comparableHistory.length > 1
    ? Math.round(((comparableHistory.at(-1)?.total ?? 0) - (comparableHistory[0]?.total ?? 0)) * 10) / 10
    : null;
  const facts = (snapshot?.facts ?? []).filter((f: Fact) => f.value !== null && f.value !== undefined);
  const noDataCount = score?.no_data.length ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-5 flex-wrap">
        <div className="min-w-0 flex-1">
          <div className="text-[12.5px] text-muted">
            <Link href="/" className="link">
              Рейтинг
            </Link>
            <span className="mx-1.5">/</span>
            {repo.org}
          </div>
          <h1 className="text-[25px] font-semibold tracking-tight mt-1 break-all">{repo.full_name}</h1>
          <div className="flex items-center gap-3 mt-1.5 flex-wrap text-[13px]">
            <a href={repo.web_url} target="_blank" rel="noreferrer" className="link">
              Открыть в SourceCraft ↗
            </a>
            {repo.language && <span className="pill bg-surface-2 border-line text-muted">{repo.language}</span>}
          {repo.visibility !== "public" && <span className="pill bg-warn-soft text-warn border-warn/20">Закрытый репозиторий</span>}
          {repo.analysis_scope === "personal" && <span className="pill bg-surface-2 border-line text-muted">Персональный анализ</span>}
          </div>
          {repo.description && <p className="text-muted mt-2 max-w-[740px]">{repo.description}</p>}
        </div>
        <div className="flex items-start gap-2">
          <a href={`${API_BASE}/api/v1/repos/${org}/${slug}/report.md`} className="btn">
            Отчёт Markdown
          </a>
          <a href={`${API_BASE}/api/v1/repos/${org}/${slug}/report.pdf`} className="btn">
            Отчёт PDF
          </a>
          <AnalyzeButton org={org} slug={slug} isPrivate={repo.analysis_scope === "personal"} />
        </div>
      </div>

      <div className="card p-6 flex flex-col lg:flex-row gap-6 lg:gap-8 items-start lg:items-center">
        <div className="w-full flex justify-center lg:w-auto lg:block">
          <ScoreRing value={score?.total ?? null} />
        </div>
        <div className="min-w-0 w-full flex-1 space-y-3">
          <div>
            <div className="text-[19px] font-semibold">{score?.verdict ?? "Анализ не выполнен"}</div>
            {score && (
              <div className="text-muted text-[13px] mt-1">
                Охват данных <b className="text-ink">{Math.round(score.confidence * 100)}%</b> — доля веса категорий, для которых хватило данных; не вероятность точности Score
                {noDataCount > 0 && <> · показателей без данных: {noDataCount}</>}
                . <Link href="/methodology#confidence" className="link">Как это работает</Link>
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 sm:gap-x-6 gap-y-3 max-w-[620px]">
            {[
              { label: "Последняя активность", value: relativeDays(repo.last_updated) },
              { label: "Оценки сообщества", value: repo.likes || "—" },
              { label: "Метрик с данными", value: score ? `${score.coverage_pct}%` : "—" },
              { label: "Данные обновлены", value: relativeDays(snapshot?.collected_at ?? repo.last_analyzed_at) },
            ].map((x) => (
              <div key={x.label}>
                <div className="text-[11.5px] text-muted">{x.label}</div>
                <div className="text-[13.5px] font-medium mt-0.5">{x.value}</div>
              </div>
            ))}
          </div>
          {score && score.flags.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {score.flags.map((f) => (
                <span key={f.id} className="pill bg-warn-soft text-warn border-warn/25">
                  {f.title}
                </span>
              ))}
            </div>
          )}
        </div>
        {comparableHistory.length > 1 && (
          <div className="w-full lg:w-auto text-left sm:text-right shrink-0">
            <div className="text-[11.5px] text-muted mb-1">Динамика Score</div>
            <Sparkline points={comparableHistory} />
            <div className="text-[12px] mt-1.5">
              за период: <Delta value={movement} />
            </div>
          </div>
        )}
        {history.length > 1 && comparableHistory.length < 2 && score && (
          <div className="text-[12px] text-muted max-w-[190px]">
            История изменений появится после следующего анализа: прежние оценки рассчитаны по другим правилам.
          </div>
        )}
      </div>

      <ChangePanel change={view.change} />

      <DecisionPanel repo={repo} score={score} categories={categories} recommendations={recommendations} org={org} slug={slug} />

      <section className="space-y-3">
        <h2 className="text-[17px] font-semibold">Оценки по категориям</h2>
        <CategoryGrid categories={categories} />
        {score?.formula && (
          <div className="card-flat p-3.5 text-muted text-[12.5px] leading-relaxed">
            <b className="text-ink-2">Формула.</b> {score.formula}
          </div>
        )}
      </section>

      {score && (score.strengths.length > 0 || score.weaknesses.length > 0) && (
        <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {[
            { title: "Сильные стороны", items: score.strengths, mark: "✓", tone: "text-good" },
            { title: "Слабые стороны", items: score.weaknesses, mark: "!", tone: "text-bad" },
          ].map((block) => (
            <div key={block.title} className="card p-4">
              <h2 className="text-[15px] font-semibold mb-2.5">{block.title}</h2>
              {block.items.length ? (
                <ul className="space-y-1.5 text-[13px]">
                  {block.items.map((s) => (
                    <li key={s.id} className="flex gap-2">
                      <span className={`${block.tone} font-semibold shrink-0`}>{block.mark}</span>
                      <span>
                        {s.title} — <b>{s.text}</b>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted text-[13px]">Не выявлено.</p>
              )}
            </div>
          ))}
        </section>
      )}

      <section className="space-y-3">
        <div className="flex items-baseline gap-3">
          <h2 className="text-[17px] font-semibold">Рекомендации</h2>
          {recommendations.length > 0 && <span className="text-muted text-[13px]">по приоритету исправления</span>}
        </div>
        <Recommendations org={org} slug={slug} items={recommendations} total={score?.total ?? null}
          missingCategories={categories.filter((category) => category.status !== "ok").length} />
      </section>

      <section>
        <Tabs
          tabs={[
            {
              id: "how",
              label: "Как посчитано",
              content: (
                <div className="space-y-3">
                  {categories.map((c) => (
                    <MetricsTable key={c.id} category={c} facts={facts} />
                  ))}
                </div>
              ),
            },
            {
              id: "facts",
              label: `Факты (${facts.length})`,
              content: (
                <div className="card overflow-hidden">
                  <table className="tbl">
                    <thead>
                      <tr>
                        <th>Факт</th>
                        <th>Значение</th>
                        <th>Источник</th>
                      </tr>
                    </thead>
                    <tbody>
                      {facts.map((f, i) => (
                        <tr key={`${f.key}-${i}`}>
                          <td className={f.title ? "text-[12px]" : "font-mono text-[12px]"}>{f.title ?? f.key}</td>
                          <td>
                            <FactValue value={f.value} />
                          </td>
                          <td>
                            {f.url ? (
                              <a className="link" href={f.url} target="_blank" rel="noreferrer">
                                {f.source} ↗
                              </a>
                            ) : (
                              f.source
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ),
            },
            {
              id: "sources",
              label: "Сбор данных",
              content: (
                <div className="space-y-4">
                  <FreshnessPanel snapshot={snapshot} />
                  <div className="card overflow-hidden">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th>Источник</th>
                          <th>Статус</th>
                          <th>Комментарий</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(snapshot?.coverage ?? {}).map(([k, v]) => {
                          const label = COVERAGE_LABEL[v.status] ?? { text: v.status, tone: "text-muted" };
                          return (
                            <tr key={k}>
                              <td>{SOURCE_LABEL[k] ?? k}</td>
                              <td className={label.tone}>{label.text}</td>
                              <td className="text-muted">{v.note || v.error || "—"}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {score && score.no_data.length > 0 && (
                    <div className="card overflow-hidden">
                      <div className="px-4 py-3 bg-surface-2 border-b border-line font-medium flex items-center gap-2">
                        <NoDataIcon className="text-none" />
                        Нет данных — эти показатели вне расчёта Score
                      </div>
                      <table className="tbl">
                        <tbody>
                          {score.no_data.map((n) => (
                            <tr key={n.id}>
                              <td className="w-[42%]">
                                {n.title} <span className="text-muted">({CATEGORY_SHORT[n.category] ?? n.category})</span>
                              </td>
                              <td className="text-muted">{n.reason}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />
      </section>

      {repo.analysis_scope === "public" && <section className="max-w-[720px]"><BadgeSnippet org={org} slug={slug} /></section>}
    </div>
  );
}
