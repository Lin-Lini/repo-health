import Link from "next/link";
import { api, CATEGORY_ORDER, CATEGORY_SHORT, relativeDays, scoreColor, type RepoSummary } from "@/lib/api";
import { Radar, SERIES_COLORS } from "@/components/Radar";

export const dynamic = "force-dynamic";

export default async function ComparePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const s = await searchParams;
  const raw = (Array.isArray(s.repos) ? s.repos[0] : s.repos) ?? "";
  const names = raw.split(",").map((x) => x.trim()).filter(Boolean);
  const data = names.length >= 2 ? await api.compare(names).catch(() => null) : null;
  const suggestions = await api.leaderboard("?page_size=8").catch(() => [] as RepoSummary[]);
  const baseSuggestion = suggestions[0] ?? null;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">Сравнение репозиториев</h1>
        <p className="text-muted mt-1">Поставьте рядом до пяти проектов и посмотрите, чем они отличаются по категориям здоровья.</p>
      </div>

      <form action="/compare" className="card p-3 flex flex-col sm:flex-row gap-2 sm:items-center">
        <input
          name="repos"
          defaultValue={raw}
          placeholder="org/slug, org/slug"
          className="flex-1 px-3 py-1.5 rounded-lg border border-line bg-surface text-[13px] outline-none focus:border-accent focus:ring-2 focus:ring-accent-soft"
        />
        <button type="submit" className="btn">
          Сравнить
        </button>
      </form>

      {!data && (
        <div className="card p-5">
          <div className="text-[13px] text-muted mb-2">Например, из топа рейтинга:</div>
          <div className="flex flex-wrap gap-2">
            {baseSuggestion && suggestions.slice(1, 7).map((r) => (
              <Link
                key={r.id}
                href={`/compare?repos=${baseSuggestion.full_name},${r.full_name}`}
                className="chip"
              >
                {r.full_name}
              </Link>
            ))}
          </div>
        </div>
      )}

      {data && (
        <div className="grid grid-cols-1 xl:grid-cols-[440px_1fr] gap-6 items-start">
          <div className="card p-5 min-w-0">
            <div className="text-[13px] font-medium mb-1">Профиль здоровья по категориям</div>
            <p className="text-[11.5px] text-muted mb-2">
              Пунктирный участок перекинут через категорию без данных: она не участвует в расчёте.
            </p>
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
                    <td key={r.id} className="tabular-nums">{r.likes}</td>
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
      )}
    </div>
  );
}
