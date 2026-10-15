import Link from "next/link";
import { redirect } from "next/navigation";
import { api, CATEGORY_ABBR, CATEGORY_ORDER, CATEGORY_SHORT, formatDate, relativeDays, scoreColor, type RepoSummary } from "@/lib/api";
import { Delta } from "@/components/Delta";
import { CollapsibleFilters } from "@/components/CollapsibleFilters";
import { RequestPublicRepo } from "@/components/RequestPublicRepo";
import { CompareToggle, CompareTray } from "@/components/CompareSelection";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
const one = (s: Search, key: string) => (Array.isArray(s[key]) ? s[key][0] : s[key]) as string | undefined;

const SORTS = [
  { key: "score", label: "По Score" },
  { key: "likes", label: "По оценкам сообщества" },
  { key: "activity", label: "По активности" },
];
const SECURITY = [
  { key: "ok", label: "Security: 60–100" },
  { key: "issues", label: "Security: ниже 60" },
  { key: "no_data", label: "Security: нет данных" },
];
const CATEGORY_TINY: Record<string, string> = {
  security: "security",
  code_health: "код",
  activity: "активность",
  docs: "доки",
  ci: "CI/CD",
  issues: "issues",
};
const PAGE_SIZE = 50;

function buildQuery(s: Search, patch: Record<string, string | undefined>): string {
  const params = new URLSearchParams();
  const merged = {
    language: one(s, "language"),
    sort: one(s, "sort"),
    q: one(s, "q"),
    with_ci: one(s, "with_ci"),
    security_status: one(s, "security_status"),
    compare: one(s, "compare") === "1" ? "1" : undefined,
    ...patch,
  };
  for (const [k, v] of Object.entries(merged)) if (v) params.set(k, v);
  if (merged.q) params.set("include_unscored", "true");
  const qs = params.toString();
  return qs ? `?${qs}` : "/";
}

function pageHref(s: Search, page: number): string {
  return `${buildQuery(s, { page: page === 1 ? undefined : String(page) })}#catalog-results`;
}

function visiblePages(page: number, totalPages: number): (number | "…")[] {
  const numbers = totalPages <= 7
    ? Array.from({ length: totalPages }, (_, index) => index + 1)
    : [...new Set([1, totalPages, page - 1, page, page + 1]
      .filter((value) => value >= 1 && value <= totalPages))].sort((a, b) => a - b);
  return numbers.flatMap((value, index) => {
    const gap = index > 0 ? value - numbers[index - 1] : 1;
    if (gap === 2) return [value - 1, value];
    if (gap > 2) return ["…" as const, value];
    return [value];
  });
}

function Pagination({ search, page, totalPages }: { search: Search; page: number; totalPages: number }) {
  return (
    <nav aria-label="Страницы рейтинга" className="grid grid-cols-2 items-center gap-2 sm:flex sm:justify-center">
      {page > 1
        ? <Link className="btn order-2 justify-self-start sm:order-1" href={pageHref(search, page - 1)}>← Назад</Link>
        : <span className="btn order-2 justify-self-start opacity-45 cursor-not-allowed sm:order-1" aria-disabled="true">← Назад</span>}
      <div className="col-span-2 order-1 flex flex-wrap items-center justify-center gap-1.5 sm:order-2">
        {visiblePages(page, totalPages).map((item, index) => item === "…"
          ? <span key={`gap-${index}`} className="px-1.5 text-muted" aria-hidden="true">…</span>
          : item === page
            ? <span key={item} className="btn btn-primary min-w-10 justify-center tabular-nums" aria-current="page">{item}</span>
            : <Link key={item} className="btn min-w-10 justify-center tabular-nums" href={pageHref(search, item)} aria-label={`Страница ${item}`}>
                {item}
              </Link>)}
      </div>
      {page < totalPages
        ? <Link className="btn order-3 justify-self-end" href={pageHref(search, page + 1)}>Далее →</Link>
        : <span className="btn order-3 justify-self-end opacity-45 cursor-not-allowed" aria-disabled="true">Далее →</span>}
    </nav>
  );
}

function Chip({ active, href, children }: { active: boolean; href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="chip focus-ring" data-active={active}>
      {children}
    </Link>
  );
}

function StatCard({ label, value, note, tone = "ink" }: { label: string; value: React.ReactNode; note?: string; tone?: "ink" | "accent" | "teal" | "warn" }) {
  const color = tone === "accent" ? "text-accent" : tone === "teal" ? "text-teal" : tone === "warn" ? "text-warn" : "text-ink";
  return (
    <div className="metric">
      <div className={`metric-value ${color}`}>{value}</div>
      <div className="metric-label">{label}</div>
      {note && <div className="mt-1 text-[11.5px] text-muted">{note}</div>}
    </div>
  );
}

function ScoreLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12px] text-muted">
      <span className="font-medium text-ink">Подтверждённый минимум Score:</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-good" />70–100 высокий</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-warn" />40–69 средний</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-bad" />0–39 низкий</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-none" />нет данных — вне расчёта</span>
    </div>
  );
}

function HealthLabel({ total }: { total: number | null }) {
  const label = total === null ? "Без оценки" : total >= 70 ? "Высокий минимум" : total >= 40 ? "Средний минимум" : "Низкий минимум";
  return <span className="text-[11px] font-medium" style={{ color: scoreColor(total) }} title="Подтверждённый минимум; учитывайте охват и диапазон в карточке">{label}</span>;
}

function JourneyPanel({ stats, repos }: { stats: Awaited<ReturnType<typeof api.stats>> | null; repos: RepoSummary[] }) {
  const compare = repos.filter((r) => r.total !== null).slice(0, 3).map((r) => r.full_name);
  const compareHref = compare.length ? `/compare?${new URLSearchParams({ repos: compare.join(", ") }).toString()}` : "/compare";
  return (
    <section className="card p-4 md:p-5 space-y-4">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="max-w-[720px]">
          <div className="text-[12px] text-accent font-medium">SourceCraft Repo Health</div>
          <h1 className="text-[24px] font-semibold tracking-tight mt-1">Рейтинг здоровья репозиториев</h1>
          <p className="text-muted mt-1.5">
            Открытые проекты SourceCraft: оценка состояния, сильные стороны и конкретные шаги для улучшения.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href={compareHref} className="btn">Сравнить лидеров</Link>
          <Link href="/cabinet" className="btn btn-primary">Проверить свой репозиторий</Link>
        </div>
      </div>
      {stats && (
        <div className="grid grid-cols-2 gap-3 pt-3 border-t border-line">
          <StatCard label="проектов с оценкой" value={stats.scored.toLocaleString("ru-RU")} tone="accent" />
          <StatCard label="средний Score" value={stats.average_score ?? "—"} tone="teal" />
        </div>
      )}
      <div className="pt-3 border-t border-line flex flex-col gap-3">
        <ScoreLegend />
        {stats && <details className="text-[12.5px] text-muted group">
          <summary className="cursor-pointer select-none w-fit text-accent hover:underline focus-ring rounded-sm">Какие проекты входят в рейтинг?</summary>
          <p className="mt-2 max-w-[780px] leading-relaxed">
            В каталоге найдено {stats.repositories.toLocaleString("ru-RU")} открытых репозиториев SourceCraft. Score есть у {stats.scored.toLocaleString("ru-RU")}; у остальных открытых проектов оценки пока нет — анализ может ещё выполняться или данных может не хватать. Закрытые репозитории в эти числа не входят. Доступные вам закрытые проекты можно анализировать в личном кабинете.
          </p>
        </details>}
      </div>
    </section>
  );
}

function CategoryStrip({ repo }: { repo: RepoSummary }) {
  const cats = repo.categories ?? {};
  return (
    <div className="flex gap-[3px]">
      {CATEGORY_ORDER.map((id) => {
        const c = cats[id];
        const ok = c && c.status === "ok" && c.score !== null;
        return (
          <div
            key={id}
            className="flex-1 h-[22px] rounded-[3px] relative group/cell"
            style={{ background: ok ? scoreColor(c.score) : "var(--line)", opacity: ok ? 0.9 : 1 }}
          >
            <span className="pointer-events-none absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md bg-ink px-2 py-1 text-[11px] text-bg opacity-0 group-hover/cell:opacity-100 transition-opacity z-20">
              {CATEGORY_SHORT[id]}: {ok ? c.score : "нет данных"}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function QualitySnapshot({ repos }: { repos: RepoSummary[] }) {
  const scored = repos.filter((r) => r.total !== null);
  if (scored.length === 0) return null;
  const leader = [...scored].sort((a, b) => (b.total ?? -1) - (a.total ?? -1))[0];
  const latest = [...scored].sort((a, b) => new Date(b.last_analyzed_at ?? 0).getTime() - new Date(a.last_analyzed_at ?? 0).getTime())[0];
  const lowConfidence = [...scored].sort((a, b) => (a.confidence ?? 1) - (b.confidence ?? 1) || (b.total ?? 0) - (a.total ?? 0));
  const attention = lowConfidence.find((r) => r.id !== leader.id) ?? lowConfidence[0];
  const missing = CATEGORY_ORDER.filter((id) => {
    const cat = attention.categories?.[id];
    return !cat || cat.status !== "ok" || cat.score === null;
  }).map((id) => CATEGORY_TINY[id]);
  const attentionMeta = `Охват данных ${Math.round((attention.confidence ?? 0) * 100)}%${missing.length ? ` · нет данных: ${missing.slice(0, 3).join(", ")}` : ""}`;
  const compare = scored.slice(0, 3).map((r) => r.full_name);
  const items = [
    { label: "Лучший на странице", repo: leader, value: leader.total, meta: `Охват данных ${Math.round((leader.confidence ?? 0) * 100)}%` },
    { label: "Свежий анализ на странице", repo: latest, value: latest.total, meta: relativeDays(latest.last_analyzed_at) },
    { label: "Данные требуют внимания", repo: attention, value: attention.total, meta: attentionMeta },
  ];
  return (
    <section className="grid grid-cols-1 md:grid-cols-3 gap-3">
      {items.map((x) => (
        <Link key={`${x.label}-${x.repo.id}`} href={`/repo/${x.repo.org}/${x.repo.slug}`} className="card p-4 hover:border-accent transition-colors">
          <div className="text-[12px] text-muted">{x.label}</div>
          <div className="mt-1 flex items-baseline gap-2 min-w-0">
            <span className="text-[24px] font-bold tabular-nums leading-none" style={{ color: scoreColor(x.value) }}>
              {x.value ?? "—"}
            </span>
            <span className="text-[12.5px] text-muted truncate">{x.repo.full_name}</span>
          </div>
          <div className="mt-2 text-[12px] text-muted">{x.meta}</div>
        </Link>
      ))}
      {scored.length >= 2 && (
        <Link href={`/compare?${new URLSearchParams({ repos: compare.join(", ") }).toString()}`} className="btn md:col-span-3 justify-center">
          Сравнить первые {Math.min(scored.length, 3)} репозитория на странице
        </Link>
      )}
    </section>
  );
}

function Row({ repo, showRank, compareMode }: { repo: RepoSummary; showRank: boolean; compareMode: boolean }) {
  return (
    <tr>
      {compareMode && <td className="w-[62px] text-center"><CompareToggle name={repo.full_name} available={repo.total !== null} /></td>}
      <td className="num !text-left w-[58px]">
        <div className="text-muted tabular-nums">{showRank ? repo.rank : "—"}</div>
        {repo.rank_delta_30d ? (
          <div className="text-[11px]">
            <Delta value={repo.rank_delta_30d} />
          </div>
        ) : null}
      </td>
      <td className="max-w-[420px]">
        <Link href={`/repo/${repo.org}/${repo.slug}`} className="font-medium link">
          {repo.full_name}
        </Link>
        <Link href={`/portfolio/${encodeURIComponent(repo.org)}`} className="ml-2 text-[11px] text-accent hover:underline" title={`Портфель организации ${repo.org}`}>Портфель →</Link>
        {repo.description ? (
          <div className="text-muted text-[12.5px] line-clamp-1">{repo.description}</div>
        ) : (
          <div className="text-none text-[12.5px]">без описания</div>
        )}
      </td>
      <td className="w-[112px]">
        <div className="flex items-baseline gap-1.5">
          <span className="text-[17px] font-semibold tabular-nums leading-none" style={{ color: scoreColor(repo.total) }}>
            {repo.total ?? "—"}
          </span>
          {repo.confidence !== null && <span className="text-[11px] text-muted tabular-nums" title="Какая часть методики вошла в расчёт Score">
            {Math.round(repo.confidence * 100)}%
          </span>}
        </div>
        {repo.total === null && <div className="text-[11px] text-muted mt-1">не оценён</div>}
        <div className="mt-1"><HealthLabel total={repo.total} /></div>
        {repo.score_delta_30d ? (
          <div className="text-[11px] mt-1">
            <Delta value={repo.score_delta_30d} />
          </div>
        ) : null}
      </td>
      <td className="w-[300px] !px-2">
        <CategoryStrip repo={repo} />
      </td>
      <td className="w-[112px] text-muted">{repo.language ?? "—"}</td>
      <td className="num w-[86px] text-muted">{repo.likes || "—"}</td>
      <td className="w-[126px] text-muted" title={formatDate(repo.last_updated, true)}>
        {relativeDays(repo.last_updated)}
      </td>
      <td className="w-[116px] text-muted" title={formatDate(repo.last_analyzed_at, true)}>
        {relativeDays(repo.last_analyzed_at)}
      </td>
    </tr>
  );
}

function MobileRepoCard({ repo, showRank, compareMode }: { repo: RepoSummary; showRank: boolean; compareMode: boolean }) {
  return (
    <article className="card p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/repo/${repo.org}/${repo.slug}`} className="font-semibold link break-words">
            {repo.full_name}
          </Link>
          <Link href={`/portfolio/${encodeURIComponent(repo.org)}`} className="ml-2 text-[11px] text-accent hover:underline">Портфель →</Link>
          {repo.description ? <p className="text-muted text-[12.5px] mt-1 line-clamp-2">{repo.description}</p> : <p className="text-none text-[12.5px] mt-1">без описания</p>}
        </div>
        <div className="text-right shrink-0">
          <div className="text-[24px] font-bold tabular-nums leading-none" style={{ color: scoreColor(repo.total) }}>
            {repo.total ?? "—"}
          </div>
          <HealthLabel total={repo.total} />
          <div className="text-[11.5px] text-muted mt-1" title="Какая часть методики вошла в расчёт Score">{repo.confidence === null ? "не оценён" : `Охват данных ${Math.round(repo.confidence * 100)}%`}</div>
        </div>
      </div>
      <CategoryStrip repo={repo} />
      <div className="grid grid-cols-2 gap-3 text-[12px]">
        <div>
          <div className="text-muted">Место</div>
          <div className="font-medium tabular-nums">{showRank ? repo.rank : "—"} {repo.rank_delta_30d ? <Delta value={repo.rank_delta_30d} /> : null}</div>
        </div>
        <div>
          <div className="text-muted">Динамика Score</div>
          <div className="font-medium tabular-nums">{repo.score_delta_30d ? <Delta value={repo.score_delta_30d} /> : "—"}</div>
        </div>
        <div>
          <div className="text-muted">Язык</div>
          <div className="font-medium">{repo.language ?? "—"}</div>
        </div>
        <div>
          <div className="text-muted">Анализ</div>
          <div className="font-medium">{relativeDays(repo.last_analyzed_at)}</div>
        </div>
      </div>
      {compareMode && <CompareToggle name={repo.full_name} available={repo.total !== null} compact />}
      <Link href={`/repo/${repo.org}/${repo.slug}`} className="btn justify-center w-full">
        Открыть анализ
      </Link>
    </article>
  );
}

export default async function LeaderboardPage({ searchParams }: { searchParams: Promise<Search> }) {
  const s = await searchParams;
  const rawPage = Number(one(s, "page") ?? 1);
  const requestedPage = Number.isSafeInteger(rawPage) && rawPage >= 1 ? rawPage : 1;
  if (one(s, "page") && requestedPage !== rawPage) redirect(buildQuery(s, { page: undefined }));
  const sort = one(s, "sort") ?? "score";
  const compareMode = one(s, "compare") === "1";
  const activeFilters = [one(s, "q"), one(s, "language"), one(s, "with_ci"), one(s, "security_status")].filter(Boolean).length;
  const sortLabel = SORTS.find((item) => item.key === sort)?.label ?? SORTS[0].label;
  const countQuery = buildQuery(s, { page: undefined });
  const [countResult, languagesResult, statsResult] = await Promise.allSettled([
    api.leaderboardCount(countQuery.startsWith("?") ? countQuery : ""),
    api.languages(),
    api.stats(),
  ]);
  const count = countResult.status === "fulfilled" ? countResult.value.total : 0;
  const totalPages = Math.max(1, Math.ceil(count / PAGE_SIZE));
  if (countResult.status === "fulfilled" && requestedPage > totalPages) {
    redirect(buildQuery(s, { page: totalPages === 1 ? undefined : String(totalPages) }));
  }
  const page = requestedPage;
  const query = buildQuery(s, { page: String(page), page_size: String(PAGE_SIZE) });
  const reposResult = await api.leaderboard(query.startsWith("?") ? query : "").then(
    (value) => ({ value, error: false }),
    () => ({ value: [] as RepoSummary[], error: true }),
  );
  const repos = reposResult.value;
  const loadError = countResult.status === "rejected" || reposResult.error;
  const languages = languagesResult.status === "fulfilled" ? languagesResult.value : [];
  const stats = statsResult.status === "fulfilled" ? statsResult.value : null;
  const firstShown = count > 0 ? (page - 1) * PAGE_SIZE + 1 : 0;
  const lastShown = Math.min(page * PAGE_SIZE, count);

  return (
    <div className="compare-page space-y-5">
      <JourneyPanel stats={stats} repos={repos} />

      <div id="catalog" className="flex items-end justify-between gap-4 flex-wrap pt-1">
        <div>
          <h2 className="text-[18px] font-semibold tracking-tight">Репозитории с оценкой</h2>
          <p className="text-muted text-[13px] mt-1">Выберите проект, чтобы увидеть расчёт и рекомендации. <Link href="/methodology#confidence" className="link">Об охвате данных</Link></p>
        </div>
      </div>

      <CollapsibleFilters activeFilters={activeFilters} sortLabel={sortLabel}>
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(280px,360px)_1fr] gap-3 xl:items-start">
          <form action="/" className="flex items-center gap-2">
            {compareMode && <input type="hidden" name="compare" value="1" />}
            {sort !== "score" && <input type="hidden" name="sort" value={sort} />}
            {one(s, "language") && <input type="hidden" name="language" value={one(s, "language")} />}
            {one(s, "with_ci") && <input type="hidden" name="with_ci" value={one(s, "with_ci")} />}
            {one(s, "security_status") && <input type="hidden" name="security_status" value={one(s, "security_status")} />}
            <input
              name="q"
              defaultValue={one(s, "q") ?? ""}
              placeholder="Поиск: org/slug"
              className="px-3 py-1.5 rounded-lg border border-line bg-surface text-[13px] w-full focus-ring"
            />
            <button type="submit" className="btn">
              Найти
            </button>
          </form>
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted text-[12.5px] w-[86px] shrink-0">Сортировка</span>
              {SORTS.map((x) => (
                <Chip key={x.key} active={sort === x.key} href={buildQuery(s, { sort: x.key === "score" ? undefined : x.key, page: undefined })}>
                  {x.label}
                </Chip>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted text-[12.5px] w-[86px] shrink-0">Фильтры</span>
              <Chip active={one(s, "with_ci") === "true"} href={buildQuery(s, { with_ci: one(s, "with_ci") === "true" ? undefined : "true", page: undefined })}>
                CI настроен
              </Chip>
              {SECURITY.map((x) => (
                <Chip
                  key={x.key}
                  active={one(s, "security_status") === x.key}
                  href={buildQuery(s, { security_status: one(s, "security_status") === x.key ? undefined : x.key, page: undefined })}
                >
                  {x.label}
                </Chip>
              ))}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 pt-3 border-t border-line">
          <span className="text-muted text-[12.5px] mr-1">Язык</span>
          <Chip active={!one(s, "language")} href={buildQuery(s, { language: undefined, page: undefined })}>
            все
          </Chip>
          {languages.slice(0, 15).map((l) => (
            <Chip
              key={l.language}
              active={one(s, "language") === l.language}
              href={buildQuery(s, { language: one(s, "language") === l.language ? undefined : l.language, page: undefined })}
            >
              {l.language === "none" ? "не определён" : l.language}
              <span className="opacity-55 tabular-nums">{l.count}</span>
            </Chip>
          ))}
        </div>
        {(activeFilters > 0 || sort !== "score") && (
          <div className="pt-2 border-t border-line">
            <Link href={compareMode ? "/?compare=1#catalog-results" : "/"} className="text-[12.5px] link">Сбросить поиск, фильтры и сортировку</Link>
          </div>
        )}
      </CollapsibleFilters>

      {!loadError && page === 1 && <QualitySnapshot repos={repos} />}

      <div id="catalog-results" className="scroll-mt-24 flex flex-wrap items-center justify-between gap-2 text-[13px] text-muted">
        <span>{loadError ? "Результаты временно недоступны" : count > 0
          ? `Показаны ${firstShown.toLocaleString("ru-RU")}–${lastShown.toLocaleString("ru-RU")} из ${count.toLocaleString("ru-RU")}`
          : "По этим условиям совпадений нет"}</span>
        {!loadError && count > 0 && <span>Страница {page} из {totalPages}</span>}
      </div>
      {compareMode && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent/30 bg-accent-soft px-3.5 py-2.5 text-[12.5px]">
        <span>Режим сравнения: отметьте от двух до пяти проектов. Выбор сохранится при поиске и переходе по страницам.</span>
        <Link href={`${buildQuery(s, { compare: undefined, page: undefined })}#catalog-results`} className="link shrink-0">Закрыть режим</Link>
      </div>}

      {!loadError && repos.length > 0 && <div className="card overflow-x-auto hidden lg:block">
        <table className={`tbl ${compareMode ? "min-w-[1180px]" : "min-w-[1110px]"}`}>
          <thead>
            <tr>
              {compareMode && <th className="text-center" title="Добавить репозиторий к сравнению">Выбрать</th>}
              <th>Место</th>
              <th>Репозиторий</th>
              <th title="Score и охват данных">Score</th>
              <th className="!px-2 w-[300px]">
                <div className="flex gap-[3px]">
                  {CATEGORY_ORDER.map((id) => (
                    <span key={id} className="flex-1 text-center text-[10px] leading-tight">
                      {CATEGORY_ABBR[id]}
                    </span>
                  ))}
                </div>
              </th>
              <th>Язык</th>
              <th className="num">Оценки</th>
              <th>Активность</th>
              <th>Анализ</th>
            </tr>
          </thead>
          <tbody>
            {repos.map((r) => (
              <Row key={r.id} repo={r} showRank={sort === "score"} compareMode={compareMode} />
            ))}
          </tbody>
        </table>
      </div>}

      {loadError && (
        <div className="card p-6 md:p-10 text-center" role="alert">
          <div className="text-[15px] font-medium">Не удалось загрузить рейтинг</div>
          <p className="text-muted mt-1.5 text-[13px]">Проверьте соединение и попробуйте ещё раз.</p>
          <a className="btn mt-4" href={query}>Повторить</a>
        </div>
      )}

      {!loadError && repos.length === 0 && (
        <div className="card p-6 md:p-10 text-center">
          <div className="text-[15px] font-medium">Нет репозиториев по этим условиям</div>
          <p className="text-muted mt-1.5 text-[13px]">Измените фильтры или поисковый запрос.</p>
          {activeFilters > 0 && <Link className="btn mt-4" href={compareMode ? "/?compare=1#catalog-results" : "/"}>Сбросить условия</Link>}
          {one(s, "q") && stats?.can_request_repository && <RequestPublicRepo initialRef={one(s, "q") ?? ""} />}
        </div>
      )}

      {!loadError && repos.length > 0 && (
        <div className="lg:hidden space-y-3">
          {repos.map((r) => (
            <MobileRepoCard key={r.id} repo={r} showRank={sort === "score"} compareMode={compareMode} />
          ))}
        </div>
      )}

      {!loadError && count > 0 && <Pagination search={s} page={page} totalPages={totalPages} />}
      {compareMode && <CompareTray />}
    </div>
  );
}
