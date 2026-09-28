import Link from "next/link";
import { api, CATEGORY_ABBR, CATEGORY_ORDER, CATEGORY_SHORT, formatDate, relativeDays, scoreColor, type RepoSummary } from "@/lib/api";
import { Delta } from "@/components/Delta";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
const one = (s: Search, key: string) => (Array.isArray(s[key]) ? s[key][0] : s[key]) as string | undefined;

const SORTS = [
  { key: "score", label: "По Score" },
  { key: "likes", label: "По оценкам сообщества" },
  { key: "activity", label: "По активности" },
];
const SECURITY = [
  { key: "ok", label: "Security: без замечаний" },
  { key: "issues", label: "Security: есть проблемы" },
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

function buildQuery(s: Search, patch: Record<string, string | undefined>): string {
  const params = new URLSearchParams();
  const merged = {
    language: one(s, "language"),
    sort: one(s, "sort"),
    q: one(s, "q"),
    with_ci: one(s, "with_ci"),
    security_status: one(s, "security_status"),
    ...patch,
  };
  for (const [k, v] of Object.entries(merged)) if (v) params.set(k, v);
  const qs = params.toString();
  return qs ? `?${qs}` : "/";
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
      <span className="font-medium text-ink">Шкала:</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-good" />70–100 устойчиво</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-warn" />40–69 есть риски</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-bad" />0–39 требует внимания</span>
      <span className="inline-flex items-center gap-1.5"><span className="score-dot text-none" />нет данных не штрафуется</span>
    </div>
  );
}

function JourneyPanel({ stats, repos }: { stats: Awaited<ReturnType<typeof api.stats>> | null; repos: RepoSummary[] }) {
  const compare = repos.filter((r) => r.total !== null).slice(0, 3).map((r) => r.full_name).join(",");
  const steps = [
    {
      title: "Найти проект",
      text: "Откройте карточку из рейтинга: там видно факты, источники и рекомендации.",
      href: "#catalog",
      action: "К рейтингу",
    },
    {
      title: "Сравнить кандидатов",
      text: "Поставьте рядом до пяти репозиториев и посмотрите профиль категорий.",
      href: compare ? `/compare?repos=${compare}` : "/compare",
      action: "Сравнить",
    },
    {
      title: "Проверить свой репозиторий",
      text: "Подключите токен SourceCraft, запустите анализ и загрузите SARIF/SBOM для Security.",
      href: "/cabinet",
      action: "В кабинет",
    },
  ];
  return (
    <section className="grid grid-cols-1 lg:grid-cols-[1.2fr_0.8fr] gap-4 items-stretch">
      <div className="card p-5">
        <div className="flex items-start justify-between gap-5 flex-wrap">
          <div className="max-w-[680px]">
            <div className="text-[12px] text-accent font-medium">SourceCraft Repo Health</div>
            <h1 className="text-[26px] font-semibold tracking-tight mt-1">Рейтинг здоровья репозиториев, который объясняет каждую оценку</h1>
            <p className="text-muted mt-2">
              Score считает техническое состояние проекта по фактам из SourceCraft: код, активность, документация, CI/CD, issues и AppSec-данные.
              Популярность показана отдельно и не подменяет качество.
            </p>
          </div>
          {stats && (
            <div className="grid grid-cols-2 gap-x-6 gap-y-4 min-w-[270px]">
              <StatCard label="в каталоге" value={stats.repositories.toLocaleString("ru-RU")} />
              <StatCard label="с рассчитанным Score" value={stats.scored.toLocaleString("ru-RU")} tone="accent" />
              <StatCard label="покрытие анализа" value={`${stats.score_coverage_pct}%`} tone="teal" />
              <StatCard label="к скринингу" value={stats.screening.needs_screening.toLocaleString("ru-RU")} tone="warn" />
            </div>
          )}
        </div>
        <div className="mt-5 pt-4 border-t border-line flex flex-col md:flex-row md:items-center gap-3 md:justify-between">
          <ScoreLegend />
          {stats && (
            <div className="text-[12px] text-muted md:text-right">
              SourceCraft · каталог {relativeDays(stats.sync.catalog_synced_at)} · анализ {relativeDays(stats.sync.last_analysis_at)}
            </div>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-1 gap-3">
        {steps.map((step, i) => (
          <Link key={step.title} href={step.href} className="card p-4 hover:border-accent transition-colors focus-ring">
            <div className="flex items-center gap-2">
              <span className="inline-flex size-6 items-center justify-center rounded-md bg-accent-soft text-accent text-[12px] font-semibold">{i + 1}</span>
              <span className="font-medium text-[13.5px]">{step.title}</span>
            </div>
            <p className="text-muted text-[12.5px] mt-2">{step.text}</p>
            <div className="text-accent text-[12.5px] mt-3 font-medium">{step.action} →</div>
          </Link>
        ))}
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
            <span className="pointer-events-none absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md bg-ink px-2 py-1 text-[11px] text-white opacity-0 group-hover/cell:opacity-100 transition-opacity z-20">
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
  const attentionMeta = `${Math.round((attention.confidence ?? 0) * 100)}% достоверность${missing.length ? ` · нет данных: ${missing.slice(0, 3).join(", ")}` : ""}`;
  const compare = scored.slice(0, 3).map((r) => r.full_name).join(",");
  const items = [
    { label: "Лучший Score", repo: leader, value: leader.total, meta: `${Math.round((leader.confidence ?? 0) * 100)}% достоверность` },
    { label: "Самый свежий анализ", repo: latest, value: latest.total, meta: relativeDays(latest.last_analyzed_at) },
    { label: "Низкая достоверность", repo: attention, value: attention.total, meta: attentionMeta },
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
        <Link href={`/compare?repos=${compare}`} className="btn md:col-span-3 justify-center">
          Сравнить первые {Math.min(scored.length, 3)} репозитория из текущей выдачи
        </Link>
      )}
    </section>
  );
}

function Row({ repo, showRank }: { repo: RepoSummary; showRank: boolean }) {
  const confidence = repo.confidence ?? 1;
  return (
    <tr>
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
          <span className="text-[11px] text-muted tabular-nums" title="Достоверность: доля веса категорий, по которым есть данные">
            {Math.round(confidence * 100)}%
          </span>
        </div>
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

function MobileRepoCard({ repo, showRank }: { repo: RepoSummary; showRank: boolean }) {
  const confidence = repo.confidence ?? 1;
  return (
    <article className="card p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/repo/${repo.org}/${repo.slug}`} className="font-semibold link break-words">
            {repo.full_name}
          </Link>
          {repo.description ? <p className="text-muted text-[12.5px] mt-1 line-clamp-2">{repo.description}</p> : <p className="text-none text-[12.5px] mt-1">без описания</p>}
        </div>
        <div className="text-right shrink-0">
          <div className="text-[24px] font-bold tabular-nums leading-none" style={{ color: scoreColor(repo.total) }}>
            {repo.total ?? "—"}
          </div>
          <div className="text-[11.5px] text-muted mt-1">{Math.round(confidence * 100)}%</div>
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
      <Link href={`/repo/${repo.org}/${repo.slug}`} className="btn justify-center w-full">
        Открыть анализ
      </Link>
    </article>
  );
}

export default async function LeaderboardPage({ searchParams }: { searchParams: Promise<Search> }) {
  const s = await searchParams;
  const page = Number(one(s, "page") ?? 1);
  const sort = one(s, "sort") ?? "score";
  const query = buildQuery(s, { page: String(page), page_size: "50" });
  const [repos, languages, stats] = await Promise.all([
    api.leaderboard(query.startsWith("?") ? query : "").catch(() => [] as RepoSummary[]),
    api.languages().catch(() => []),
    api.stats().catch(() => null),
  ]);

  return (
    <div className="space-y-5">
      <JourneyPanel stats={stats} repos={repos} />

      <div id="catalog" className="flex items-end justify-between gap-4 flex-wrap pt-1">
        <div>
          <h2 className="text-[18px] font-semibold tracking-tight">Каталог с оценкой здоровья</h2>
          <p className="text-muted text-[13px] mt-1">Фильтруйте, сравнивайте и переходите в подробный анализ с фактами.</p>
        </div>
        {stats && <StatCard label="средний Score по оценённым" value={stats.average_score ?? "—"} />}
      </div>

      <div className="card p-3.5 space-y-3 sticky top-[66px] z-20">
        <div className="flex flex-wrap items-center gap-2">
          <form action="/" className="flex flex-wrap items-center gap-2">
            {sort !== "score" && <input type="hidden" name="sort" value={sort} />}
            {one(s, "language") && <input type="hidden" name="language" value={one(s, "language")} />}
            {one(s, "with_ci") && <input type="hidden" name="with_ci" value={one(s, "with_ci")} />}
            {one(s, "security_status") && <input type="hidden" name="security_status" value={one(s, "security_status")} />}
            <input
              name="q"
              defaultValue={one(s, "q") ?? ""}
              placeholder="Поиск: org/slug"
              className="px-3 py-1.5 rounded-lg border border-line bg-surface text-[13px] w-[210px] focus-ring"
            />
            <button type="submit" className="btn">
              Найти
            </button>
          </form>
          <span className="w-px h-5 bg-line mx-1" />
          {SORTS.map((x) => (
            <Chip key={x.key} active={sort === x.key} href={buildQuery(s, { sort: x.key === "score" ? undefined : x.key, page: undefined })}>
              {x.label}
            </Chip>
          ))}
          <span className="w-px h-5 bg-line mx-1" />
          <Chip active={one(s, "with_ci") === "true"} href={buildQuery(s, { with_ci: one(s, "with_ci") === "true" ? undefined : "true", page: undefined })}>
            С настроенным CI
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
        <div className="flex flex-wrap items-center gap-1.5 pt-2.5 border-t border-line">
          <span className="text-muted text-[12.5px] mr-1">Язык:</span>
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
      </div>

      <QualitySnapshot repos={repos} />

      <div className="card overflow-hidden hidden lg:block">
        <table className="tbl">
          <thead>
            <tr>
              <th>Место</th>
              <th>Репозиторий</th>
              <th title="Score и достоверность оценки">Score</th>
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
              <Row key={r.id} repo={r} showRank={sort === "score"} />
            ))}
          </tbody>
        </table>
        {repos.length === 0 && (
          <div className="p-12 text-center">
            <div className="text-[15px] font-medium">Нет репозиториев по этим условиям</div>
            <p className="text-muted mt-1.5 text-[13px]">
              Снимите часть фильтров или убедитесь, что каталог проанализирован: <code className="font-mono">make discover</code>, затем{" "}
              <code className="font-mono">make worker</code>.
            </p>
          </div>
        )}
      </div>

      {repos.length > 0 && (
        <div className="lg:hidden space-y-3">
          {repos.map((r) => (
            <MobileRepoCard key={r.id} repo={r} showRank={sort === "score"} />
          ))}
        </div>
      )}

      {repos.length > 0 && (
        <div className="flex items-center gap-4 text-[13px]">
          {page > 1 && (
            <Link className="btn" href={buildQuery(s, { page: page - 1 === 1 ? undefined : String(page - 1) })}>
              ← Предыдущая
            </Link>
          )}
          <span className="text-muted">Страница {page}</span>
          {repos.length === 50 && (
            <Link className="btn" href={buildQuery(s, { page: String(page + 1) })}>
              Следующая →
            </Link>
          )}
        </div>
      )}
    </div>
  );
}
