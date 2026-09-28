import Link from "next/link";
import { notFound } from "next/navigation";
import { cookies } from "next/headers";
import { API_BASE, api, CATEGORY_SHORT, formatDate, relativeDays, scoreColor, type Category, type Fact, type HistoryImpact, type RepoView } from "@/lib/api";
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
const KIND_LABEL: Record<string, string> = { full: "полный", light: "облегчённый", empty: "пустой репозиторий" };

function fmtScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return (Math.round(value * 10) / 10).toString();
}

function ImpactPanel({ impact }: { impact: HistoryImpact | null }) {
  if (!impact) return null;
  return (
    <section className="card p-4 flex items-center gap-5 flex-wrap border-l-[3px] border-l-accent">
      <div className="min-w-[220px]">
        <div className="text-[12px] text-muted">Изменение за период</div>
        <div className="mt-1 flex items-baseline gap-2.5">
          <span className="text-[26px] font-bold tabular-nums leading-none" style={{ color: scoreColor(impact.after) }}>
            {fmtScore(impact.after)}
          </span>
          <span className="text-muted text-[13px]">
            было {fmtScore(impact.before)} · <Delta value={impact.delta} />
          </span>
        </div>
      </div>
      <div className="h-10 w-px bg-line hidden md:block" />
      <div className="flex-1 min-w-[280px]">
        <div className="text-[13px] font-medium">Что изменилось заметнее всего</div>
        {impact.category_deltas.length ? (
          <div className="mt-2 flex flex-wrap gap-2">
            {impact.category_deltas.map((c) => (
              <span key={c.id} className="pill bg-surface-2 border-line text-muted">
                {CATEGORY_SHORT[c.id]}: {fmtScore(c.before)} → {fmtScore(c.after)} <Delta value={c.delta} />
              </span>
            ))}
          </div>
        ) : (
          <p className="text-muted text-[12.5px] mt-1.5">Основной вклад дали несколько небольших изменений в разных метриках.</p>
        )}
      </div>
      <div className="text-[12px] text-muted">
        {formatDate(impact.from)} → {formatDate(impact.to)}
      </div>
    </section>
  );
}

function MetricsTable({ category }: { category: Category }) {
  const ok = category.status === "ok";
  return (
    <div className="card overflow-hidden">
      <div className="px-4 py-3 bg-surface-2 border-b border-line flex items-baseline gap-2.5 flex-wrap">
        <span className="font-medium">{category.title}</span>
        <span className="tabular-nums font-semibold" style={{ color: scoreColor(ok ? category.score : null) }}>
          {ok ? `${category.score} / 100` : "нет данных"}
        </span>
        <span className="text-muted text-[12.5px]">вес {Math.round(category.weight)}%</span>
        {category.reason && <span className="text-muted text-[12.5px] ml-auto max-w-[540px] text-right">{category.reason}</span>}
      </div>
      <table className="tbl">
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
              <td className={mt.has_data ? "font-medium" : ""}>{mt.raw_text}</td>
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

function StatusDot({ tone }: { tone: "good" | "warn" | "bad" | "none" }) {
  const color = tone === "good" ? "text-good" : tone === "warn" ? "text-warn" : tone === "bad" ? "text-bad" : "text-none";
  return <span className={`score-dot ${color} mt-[5px] shrink-0`} />;
}

function coverageText(status: string | undefined): string {
  if (!status) return "—";
  return COVERAGE_LABEL[status]?.text ?? status;
}

function DecisionPanel({
  repo,
  score,
  categories,
  recommendations,
  snapshot,
  org,
  slug,
}: {
  repo: RepoView["repository"];
  score: RepoView["score"];
  categories: Category[];
  recommendations: RepoView["recommendations"];
  snapshot: RepoView["snapshot"];
  org: string;
  slug: string;
}) {
  const known = categories.filter((c) => c.status === "ok" && c.score !== null);
  const weakest = [...known].sort((a, b) => (a.score ?? 101) - (b.score ?? 101))[0] ?? null;
  const missing = categories.filter((c) => c.status !== "ok" || c.score === null);
  const primary = recommendations[0] ?? null;
  const security = snapshot?.coverage.security?.status;
  const ci = snapshot?.coverage.ci?.status;
  const ciCategory = categories.find((category) => category.id === "ci");
  const ciSummary = ciCategory?.status === "ok" && ciCategory.reason ? "не настроен" : coverageText(ci);
  const confidence = score ? Math.round(score.confidence * 100) : null;

  return (
    <section className="grid grid-cols-1 lg:grid-cols-[1.2fr_0.8fr] gap-4">
      <div className="card p-4">
        <div className="flex items-start gap-2.5">
          <StatusDot tone={primary ? (primary.severity === "high" || primary.severity === "critical" ? "bad" : "warn") : score ? "good" : "none"} />
          <div className="min-w-0">
            <div className="text-[12px] text-muted">Фокус</div>
            <h2 className="text-[16px] font-semibold mt-0.5">
              {primary ? primary.title : score ? "Существенных рекомендаций нет" : "Ожидает анализа"}
            </h2>
            <p className="text-muted text-[13px] mt-1.5">
              {primary ? primary.action : score ? "Проект готов к сравнению и выгрузке отчёта." : "Снапшот ещё не собран."}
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
            <div className="text-[11.5px] text-muted">Достоверность</div>
            <div className="font-semibold mt-0.5">{confidence !== null ? `${confidence}%` : "—"}</div>
          </div>
          <div>
            <div className="text-[11.5px] text-muted">Нет данных</div>
            <div className="font-semibold mt-0.5">{missing.length ? missing.map((c) => CATEGORY_SHORT[c.id]).slice(0, 2).join(", ") : "нет"}</div>
          </div>
          <div>
            <div className="text-[11.5px] text-muted">AppSec / CI</div>
            <div className="font-semibold mt-0.5">{coverageText(security)} / {ciSummary}</div>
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
  const { repository: repo, score, categories, recommendations, snapshot, last_run: run, history } = view;
  const comparableHistory = score?.methodology_version
    ? history.filter((point) => point.methodology_version === score.methodology_version)
    : history;
  const movement = comparableHistory.length > 1
    ? Math.round(((comparableHistory.at(-1)?.total ?? 0) - (comparableHistory[0]?.total ?? 0)) * 10) / 10
    : null;
  const facts = (snapshot?.facts ?? []).filter((f: Fact) => f.value !== null && f.value !== undefined);
  const noDataCount = score?.no_data.length ?? 0;
  const snapshotHash = snapshot?.content_hash ? snapshot.content_hash.slice(0, 16) : "—";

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
          {repo.visibility !== "public" && <span className="pill bg-warn-soft text-warn border-warn/20">{repo.visibility}</span>}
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
                Достоверность <b className="text-ink">{Math.round(score.confidence * 100)}%</b> — доля веса категорий, по которым есть данные
                {noDataCount > 0 && <> · показателей без данных: {noDataCount}</>}
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 sm:gap-x-6 gap-y-3 max-w-[620px]">
            {[
              { label: "Последняя активность", value: relativeDays(repo.last_updated) },
              { label: "Оценки сообщества", value: repo.likes || "—" },
              { label: "Метрик с данными", value: score ? `${score.coverage_pct}%` : "—" },
              { label: "Анализ", value: `${relativeDays(repo.last_analyzed_at)}, ${KIND_LABEL[run?.kind ?? ""] ?? "—"}` },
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
            После обновления методики v{score.methodology_version} динамика начнётся со следующего анализа.
          </div>
        )}
      </div>

      <ImpactPanel impact={view.impact} />

      <DecisionPanel repo={repo} score={score} categories={categories} recommendations={recommendations} snapshot={snapshot} org={org} slug={slug} />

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
        <Recommendations org={org} slug={slug} items={recommendations} total={score?.total ?? null} />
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
                    <MetricsTable key={c.id} category={c} />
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
                          <td className="font-mono text-[12px]">{f.key}</td>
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

      <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {repo.analysis_scope === "public" && <BadgeSnippet org={org} slug={slug} />}
        <div className="card p-4 text-[12.5px] text-muted space-y-1.5">
          <div className="text-ink font-medium text-[13px]">Воспроизводимость</div>
          <div>
            Оценка получена детерминированно из снапшота <code className="font-mono">{snapshotHash}</code> по методике
            версии {score?.methodology_version}. Повторный расчёт на тех же данных даёт тот же результат.
          </div>
          <div>
            Данные собраны {formatDate(snapshot?.collected_at, true)}, класс размера: {snapshot?.size_class}.
            {run?.unchanged && " При последнем запуске изменений не обнаружено."}
          </div>
          <div className="pt-1">
            <Link className="link" href="/methodology">
              Методика
            </Link>
            <span className="mx-1.5">·</span>
            <a className="link" href={`${API_BASE}/api/v1/repos/${org}/${slug}`}>
              JSON API
            </a>
            <span className="mx-1.5">·</span>
            {repo.analysis_scope === "public" && <Link className="link" href={`/compare?repos=${repo.full_name}`}>
              Сравнить с другим
            </Link>}
          </div>
        </div>
      </section>
    </div>
  );
}
