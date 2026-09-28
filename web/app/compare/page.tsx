import Link from "next/link";
import { api, CATEGORY_ORDER, CATEGORY_SHORT, relativeDays, scoreColor, type RepoSummary } from "@/lib/api";
import { Radar } from "@/components/Radar";
import { SERIES_COLORS } from "@/lib/chartColors";

export const dynamic = "force-dynamic";

const compareHref = (repos: string[]) => `/compare?${new URLSearchParams({ repos: repos.join(", ") }).toString()}`;

function CompareSummary({ repos }: { repos: RepoSummary[] }) {
  const scored = repos.filter((r) => r.total !== null);
  const leader = [...scored].sort((a, b) => (b.total ?? -1) - (a.total ?? -1))[0] ?? null;
  const confidenceValues = repos
    .map((r) => (r.confidence !== null ? Math.round(r.confidence * 100) : null))
    .filter((v): v is number => v !== null)
    .sort((a, b) => a - b);
  const minConfidence = confidenceValues[0] ?? null;
  const weakestCategories = repos.map((r) => {
    const cats = CATEGORY_ORDER
      .map((id) => ({ id, score: r.categories?.[id]?.score ?? null, status: r.categories?.[id]?.status ?? "no_data" }))
      .filter((c) => c.status === "ok" && c.score !== null)
      .sort((a, b) => (a.score ?? 101) - (b.score ?? 101));
    return cats[0]?.id ?? null;
  });
  const weakestCounts = weakestCategories.reduce<Record<string, number>>((acc, id) => {
    if (id) acc[id] = (acc[id] ?? 0) + 1;
    return acc;
  }, {});
  const sharedRisk = Object.entries(weakestCounts).sort((a, b) => b[1] - a[1])[0];
  const sharedRiskLabel = sharedRisk && sharedRisk[1] >= 2 ? CATEGORY_SHORT[sharedRisk[0]] : "нет общего риска";
  return (
    <section className="grid grid-cols-1 md:grid-cols-3 gap-3">
      <div className="card p-4">
        <div className="text-[12px] text-muted">Лидер по Score</div>
        <div className="mt-1 text-[18px] font-semibold truncate">{leader?.full_name ?? "—"}</div>
        <div className="mt-1 text-[13px] tabular-nums" style={{ color: scoreColor(leader?.total) }}>
          {leader?.total ?? "—"}
        </div>
      </div>
      <div className="card p-4">
        <div className="text-[12px] text-muted">Самый частый риск</div>
        <div className="mt-1 text-[18px] font-semibold">{sharedRiskLabel}</div>
        <div className="mt-1 text-[13px] text-muted">Повторяющиеся слабые категории выделены в таблице.</div>
      </div>
      <div className="card p-4">
        <div className="text-[12px] text-muted">Достоверность</div>
        <div className="mt-1 text-[18px] font-semibold">{minConfidence !== null ? `${minConfidence}%` : "—"}</div>
        <div className="mt-1 text-[13px] text-muted">Минимум среди выбранных проектов.</div>
      </div>
    </section>
  );
}

export default async function ComparePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const s = await searchParams;
  const raw = (Array.isArray(s.repos) ? s.repos[0] : s.repos) ?? "";
  const names = raw.split(",").map((x) => x.trim()).filter(Boolean);
  const visibleRepos = names.length ? names.join(", ") : raw.replace(/,\s*/g, ", ");
  const data = names.length >= 2 ? await api.compare(names).catch(() => null) : null;
  const suggestions = await api.leaderboard("?page_size=8").catch(() => [] as RepoSummary[]);
  const baseSuggestion = suggestions[0] ?? null;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">Сравнение</h1>
        <p className="text-muted mt-1">До пяти репозиториев в одном профиле Score, категорий, достоверности и активности.</p>
      </div>

      <form action="/compare" className="card p-3 flex flex-col sm:flex-row gap-2 sm:items-center">
        <input
          name="repos"
          defaultValue={visibleRepos}
          placeholder="org/slug, org/slug"
          className="flex-1 px-3 py-1.5 rounded-lg border border-line bg-surface text-[13px] focus-ring"
        />
        <button type="submit" className="btn">
          Сравнить
        </button>
      </form>

      {!data && (
        <div className="grid grid-cols-1 lg:grid-cols-[0.85fr_1.15fr] gap-4">
          <div className="card p-5">
            <div className="text-[15px] font-semibold">Подборка из рейтинга</div>
            <p className="text-muted text-[13px] mt-1.5">
              Выберите пару из каталога или укажите несколько репозиториев в формате org/slug.
            </p>
            <Link href="/" className="btn mt-4">
              Открыть каталог
            </Link>
          </div>
          <div className="card p-5">
            <div className="text-[13px] text-muted mb-2">Репозитории из рейтинга</div>
            <div className="flex flex-wrap gap-2">
              {baseSuggestion &&
                suggestions.slice(1, 7).map((r) => (
                  <Link key={r.id} href={compareHref([baseSuggestion.full_name, r.full_name])} className="chip focus-ring">
                    {baseSuggestion.full_name} + {r.full_name}
                  </Link>
                ))}
            </div>
          </div>
        </div>
      )}

      {data && (
        <>
          <CompareSummary repos={data.repositories} />
          <div className="grid grid-cols-1 xl:grid-cols-[440px_1fr] gap-6 items-start">
            <div className="card p-5 min-w-0">
              <div className="text-[13px] font-medium mb-1">Профиль категорий</div>
              <p className="text-[11.5px] text-muted mb-2">Оси без данных отображаются пунктиром и не входят в расчёт.</p>
              <div className="overflow-hidden">
                <Radar items={data.repositories} size={360} />
              </div>
              <div className="space-y-1.5 mt-3 pt-3 border-t border-line">
                {data.repositories.map((r, i) => (
                  <div key={r.id} className="flex items-center gap-2 text-[12.5px]">
                    <span className="inline-block w-2.5 h-2.5 rounded-sm shrink-0" style={{ background: SERIES_COLORS[i] }} />
                    <Link href={`/repo/${r.org}/${r.slug}`} className="link truncate">
                      {r.full_name}
                    </Link>
                    <span className="ml-auto tabular-nums font-semibold shrink-0" style={{ color: scoreColor(r.total) }}>
                      {r.total ?? "—"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div className="card overflow-x-auto min-w-0">
              <table className="tbl min-w-[560px]">
                <thead>
                  <tr>
                    <th>Показатель</th>
                    {data.repositories.map((r) => (
                      <th key={r.id} className="!text-ink">
                        <Link href={`/repo/${r.org}/${r.slug}`} className="link">
                          {r.slug}
                        </Link>
                        <div className="font-normal text-muted">{r.org}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="font-medium">Repo Health Score</td>
                    {data.repositories.map((r) => (
                      <td key={r.id} className="font-bold tabular-nums text-[15px]" style={{ color: scoreColor(r.total) }}>
                        {r.total ?? "—"}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="text-muted">Достоверность</td>
                    {data.repositories.map((r) => (
                      <td key={r.id} className="tabular-nums">
                        {r.confidence !== null ? `${Math.round(r.confidence * 100)}%` : "—"}
                      </td>
                    ))}
                  </tr>
                  {CATEGORY_ORDER.map((id) => (
                    <tr key={id}>
                      <td className="py-2 px-4">{CATEGORY_SHORT[id]}</td>
                      {data.repositories.map((r) => {
                        const c = r.categories?.[id];
                        const ok = c && c.status === "ok" && c.score !== null;
                        return (
                          <td key={r.id} className="tabular-nums" style={{ color: ok ? scoreColor(c.score) : "var(--none)" }}>
                            {ok ? c.score : "нет данных"}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  <tr>
                    <td className="text-muted">Язык</td>
                    {data.repositories.map((r) => (
                      <td key={r.id}>{r.language ?? "—"}</td>
                    ))}
                  </tr>
                  <tr>
                    <td className="text-muted">Оценки сообщества</td>
                    {data.repositories.map((r) => (
                      <td key={r.id} className="tabular-nums">
                        {r.likes}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="text-muted">Последняя активность</td>
                    {data.repositories.map((r) => (
                      <td key={r.id}>{relativeDays(r.last_updated)}</td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
