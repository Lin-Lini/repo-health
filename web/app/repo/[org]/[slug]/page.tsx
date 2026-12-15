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
import { MetricAccordion } from "@/components/MetricAccordion";
import { FactsTable } from "@/components/FactsTable";
import { AiSummary } from "@/components/AiSummary";
import { ReadmeCheck } from "@/components/ReadmeCheck";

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
  security: "Данные безопасности",
};

function fmtScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return (Math.round(value * 10) / 10).toString();
}

function changePeriod(from: string, to: string): string {
  const fromDay = formatDate(from);
  const toDay = formatDate(to);
  if (fromDay !== toDay) return `${fromDay} → ${toDay}`;
  const time = (value: string) => new Date(value).toLocaleTimeString("ru-RU", {
    hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  });
  return `${fromDay} · ${time(from)} → ${time(to)} UTC`;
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
          <p className="text-[12px] text-muted mt-1">{changePeriod(change.from, change.to)} · {change.cause === "time" ? "оценка изменилась со временем" : "обновились данные"}</p>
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
  return (
    <MetricAccordion id={category.id} title={category.title} score={category.status === "ok" ? category.score : null}
      weight={category.weight} reason={category.reason}>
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
    </MetricAccordion>
  );
}

function ScoreFormula({ score, categories }: { score: NonNullable<RepoView["score"]>; categories: Category[] }) {
  const evidence = Boolean(score.assessment);
  const included = categories.filter((category) => evidence
    ? category.status !== "not_applicable"
    : category.status === "ok" && category.score !== null);
  const excluded = categories.filter((category) => evidence
    ? category.status === "not_applicable"
    : category.status !== "ok" || category.score === null);
  const value = (category: Category) => evidence ? category.lower ?? 0 : category.score;
  const capped = score.assessment?.risks.some((risk) => score.total === risk.cap) ?? false;
  if (!included.length || score.total === null) return null;
  const totalWeight = included.reduce((sum, category) => sum + category.weight, 0);

  return (
    <div className="card score-formula p-4 sm:p-5">
      <div className="score-formula-heading">Расчёт Score</div>
      <div className="score-formula-equation" role="img" aria-label={score.formula}>
        <span className="score-formula-label" aria-hidden="true">Score</span>
        <span className="score-formula-operator" aria-hidden="true">=</span>
        <span className="score-formula-fraction" aria-hidden="true">
          <span className="score-formula-numerator">
            {included.map((category, index) => (
              <span className="score-formula-term" key={category.id}>
                {index > 0 && <span className="score-formula-plus">+</span>}
                <span title={`${category.title}: ${value(category)} балла, вес ${category.weight}%`}>
                  {fmtScore(value(category))} <span className="score-formula-times">×</span> {Math.round(category.weight)}
                </span>
              </span>
            ))}
          </span>
          <span className="score-formula-denominator">{Math.round(totalWeight)} <span>сумма весов {evidence ? "применимых" : "оценённых"} категорий</span></span>
        </span>
        <span className="score-formula-operator" aria-hidden="true">{capped ? "≥" : "="}</span>
        <strong className="score-formula-result" aria-hidden="true">{fmtScore(score.total)}</strong>
      </div>
      {(excluded.length > 0 || capped) && <p className="score-formula-note">
        {excluded.length > 0 && <>{evidence ? "Не применимо" : "Без данных"}: {excluded.map((category) => category.title).join(", ")}. Их вес не входит в знаменатель. </>}
        {capped && <>Ограничение риска: {score.assessment?.risks.map((risk) => `${risk.title} — не выше ${risk.cap}`).join("; ")}.</>}
      </p>}
    </div>
  );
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
        { label: "Сканирование безопасности", at: scanAt, empty: "дата неизвестна", note: "Дата последнего скана" },
        { label: "Завершённый запуск CI", at: lastCiAt, empty: "дата неизвестна", note: "Дата последнего доступного запуска" },
      ].map((item) => (
        <div key={item.label} className="card-flat freshness-card p-3.5">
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
  return <span className={`score-dot status-dot ${color} mt-[5px] shrink-0`} aria-hidden="true" />;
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
  const weakest = known.filter((c) => c.upper == null || c.upper < 70).sort((a, b) => (a.score ?? 101) - (b.score ?? 101))[0] ?? null;
  const missing = categories.filter((c) => c.status !== "not_applicable" && (c.status !== "ok" || c.score === null));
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
            <div className="text-[11.5px] text-muted" title="Какая часть методики вошла в расчёт Score">Охват данных</div>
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
  const earlierHistory = score?.methodology_version
    ? history.filter((point) => point.methodology_version !== score.methodology_version && point.total !== null)
    : [];
  const movement = comparableHistory.length > 1 && comparableHistory.at(-1)?.total != null && comparableHistory[0]?.total != null
    ? Math.round(((comparableHistory.at(-1)?.total ?? 0) - (comparableHistory[0]?.total ?? 0)) * 10) / 10
    : null;
  const facts = (snapshot?.facts ?? []).filter((f: Fact) => f.value !== null && f.value !== undefined);
  const noDataCount = score?.no_data.length ?? 0;
  const securitySection = snapshot?.sections.security;
  const appsecScanAt = sourceTime(securitySection, "last_scan_at");
  const securityNote = securitySection && typeof securitySection === "object"
    && (securitySection as Record<string, unknown>).source === "sourcecraft_appsec" && appsecScanAt
    ? `Скан SourceCraft от ${formatDate(appsecScanAt)}. Балл учитывает известные находки; полный охват проверок не подтверждён.`
    : null;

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

      <div className="card p-6">
      <div className="flex flex-col lg:flex-row gap-6 lg:gap-8 items-start lg:items-center">
        <div className="w-full flex justify-center lg:w-auto lg:block">
          <ScoreRing value={score?.total ?? null} />
        </div>
        <div className="min-w-0 w-full flex-1 space-y-3">
          <div>
            <div className="text-[19px] font-semibold">{score?.verdict ?? "Анализ не выполнен"}</div>
            {score && (
              <div className="text-muted text-[13px] mt-1">
                Охват данных <b className="text-ink">{Math.round(score.confidence * 100)}%</b>: доля веса применимых проверок с известным результатом
                {noDataCount > 0 && <> · метрик без данных: {noDataCount}</>}.
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 sm:gap-x-6 gap-y-3 max-w-[620px]">
            {[
              { label: "Последняя активность", value: relativeDays(repo.last_updated) },
              { label: "Оценки сообщества", value: repo.likes || "—" },
              { label: "Охват проверок", value: score ? `${score.coverage_pct}%` : "—" },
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
        {earlierHistory.length > 0 && comparableHistory.length < 2 && (
          <details className="group w-full lg:w-[220px] shrink-0 rounded-xl border border-line bg-surface-2/60 text-[12px]">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-xl px-3 py-2.5 font-medium text-ink transition-colors hover:bg-accent-soft focus-ring [&::-webkit-details-marker]:hidden">
              <span>Прежние оценки <span className="text-muted">({earlierHistory.length})</span></span>
              <span aria-hidden="true" className="text-accent transition-transform group-open:rotate-180 motion-reduce:transition-none">⌄</span>
            </summary>
            <div className="border-t border-line px-3 pb-3 pt-2.5">
              <p className="text-muted leading-snug">Эти баллы получены по прежней методике. Разницу с текущим Score не считаем.</p>
              <ul className="mt-2 max-h-[150px] space-y-1 overflow-y-auto tabular-nums">
                {earlierHistory.toReversed().map((point) => (
                  <li key={point.day} className="flex justify-between gap-3">
                    <span className="text-muted">{formatDate(point.day)}</span>
                    <strong className="font-semibold">{fmtScore(point.total)}</strong>
                  </li>
                ))}
              </ul>
            </div>
          </details>
        )}
      </div>
      {score && <div className="mt-4 flex justify-end border-t border-line pt-3">
        <Link href="/methodology#confidence" className="link text-[12.5px] font-medium">Как это работает <span aria-hidden="true">↗</span></Link>
      </div>}
      </div>

      <ChangePanel change={view.change} />

      <DecisionPanel repo={repo} score={score} categories={categories} recommendations={recommendations} org={org} slug={slug} />

      {repo.analysis_scope === "public" && score?.total !== null && score?.total !== undefined && (
        <AiSummary org={org} slug={slug} />
      )}
      {repo.analysis_scope === "public" && facts.some((fact) => fact.key === "files.readme" &&
        typeof fact.value === "object" && fact.value !== null && "present" in fact.value && fact.value.present) && (
        <ReadmeCheck org={org} slug={slug} />
      )}

      <section id="metrics" className="space-y-3">
        <h2 className="text-[17px] font-semibold">Оценки по категориям</h2>
        <CategoryGrid categories={categories} securityNote={securityNote} />
        {score && <ScoreFormula score={score} categories={categories} />}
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

      <section id="recommendations" className="space-y-3">
        <div className="flex items-baseline gap-3">
          <h2 className="text-[17px] font-semibold">Рекомендации</h2>
          {recommendations.length > 0 && <span className="text-muted text-[13px]">по приоритету исправления</span>}
        </div>
        <Recommendations org={org} slug={slug} items={recommendations} total={score?.total ?? null}
          missingCategories={categories.filter((category) => category.status !== "ok").length} />
      </section>

      <section id="sources">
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
                <FactsTable facts={facts} />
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
                        Нет данных — результат этих проверок неизвестен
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
