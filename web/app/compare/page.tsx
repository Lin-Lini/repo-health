import Link from "next/link";
import { api, CATEGORY_ORDER, CATEGORY_SHORT, relativeDays, scoreColor, type RepoSummary } from "@/lib/api";
import { Radar } from "@/components/Radar";
import { CompareSelectionSync } from "@/components/CompareSelection";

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
  const sharedRiskLabel = sharedRisk && sharedRisk[1] >= 2 ? CATEGORY_SHORT[sharedRisk[0]] : null;
  return (
    <section className={`grid grid-cols-1 gap-3 ${sharedRiskLabel ? "md:grid-cols-3" : "md:grid-cols-2"}`}>
      <div className="card p-4">
        <div className="text-[12px] text-muted">Лидер по Score</div>
        <div className="mt-1 text-[18px] font-semibold truncate">{leader?.full_name ?? "—"}</div>
        <div className="mt-1 text-[13px] tabular-nums" style={{ color: scoreColor(leader?.total) }}>
          {leader?.total ?? "—"}
        </div>
      </div>
      {sharedRiskLabel && <div className="card p-4">
        <div className="text-[12px] text-muted">Самый частый риск</div>
        <div className="mt-1 text-[18px] font-semibold">{sharedRiskLabel}</div>
        <div className="mt-1 text-[13px] text-muted">Повторяющиеся слабые категории выделены в таблице.</div>
      </div>}
      <div className="card p-4">
        <div className="text-[12px] text-muted">Охват данных</div>
        <div className="mt-1 text-[18px] font-semibold">{minConfidence !== null ? `${minConfidence}%` : "—"}</div>
        <div className="mt-1 text-[13px] text-muted">Минимальный охват категорий среди проектов. Это не вероятность точности Score. <Link href="/methodology#confidence" className="link">Подробнее</Link></div>
      </div>
    </section>
  );
}

export default async function ComparePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const s = await searchParams;
  const raw = (Array.isArray(s.repos) ? s.repos[0] : s.repos) ?? "";
  const names = raw.split(",").map((x) => x.trim()).filter(Boolean);
  const visibleRepos = names.length ? names.join(", ") : raw.replace(/,\s*/g, ", ");
  const tooMany = names.length > 5;
  const duplicate = new Set(names).size !== names.length;
  const data = names.length >= 2 && !tooMany && !duplicate ? await api.compare(names).catch(() => null) : null;
  const commonBasis = data?.common_basis;
  const suggestions = await api.leaderboard("?page_size=8").catch(() => [] as RepoSummary[]);
  const baseName = names.length === 1 ? names[0] : suggestions[0]?.full_name ?? null;
  const suggestionOptions = suggestions.filter((repo) => repo.full_name !== baseName).slice(0, 6);
  const error = tooMany ? "Можно сравнить не больше пяти репозиториев. Уберите лишний проект или поправьте ручной ввод."
    : duplicate ? "Один репозиторий указан несколько раз. Удалите повтор или поправьте ручной ввод."
      : names.length >= 2 && !data ? "Не удалось собрать сравнение. Проверьте, что все проекты есть в публичном рейтинге." : null;

  return (
    <div className="space-y-5">
      {s.repos !== undefined && !tooMany && !duplicate && <CompareSelectionSync names={names} />}
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">Сравнение</h1>
        <p className="text-muted mt-1">До пяти репозиториев в одном профиле Score, категорий, охвата данных и активности.</p>
      </div>

      <section className="card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-[13px] font-medium">Выбранные проекты <span className="text-muted font-normal">{names.length} из 5</span></div>
          <Link href="/?compare=1#catalog-results" className="btn">+ Выбрать из рейтинга</Link>
        </div>
        {names.length > 0 ? <div className="flex flex-wrap gap-2 mt-3">
          {names.map((name, index) => <span key={`${name}-${index}`} className="compare-selected-chip">
            <span className="break-all">{name}</span>
            <Link href={compareHref(names.filter((_, itemIndex) => itemIndex !== index))} aria-label={`Убрать ${name} из сравнения`} className="focus-ring rounded text-muted hover:text-bad">×</Link>
          </span>)}
        </div> : <p className="mt-2 text-[12.5px] text-muted">Отметьте проекты в рейтинге или введите адреса вручную.</p>}
        <details className="mt-3 text-[12.5px]">
          <summary className="cursor-pointer text-muted hover:text-ink focus-ring rounded w-fit">Ввести адреса вручную</summary>
          <form action="/compare" className="mt-2 flex flex-col sm:flex-row gap-2 sm:items-center">
            <input
              name="repos"
              defaultValue={visibleRepos}
              placeholder="Например: org/project, another-org/project"
              aria-label="Репозитории для сравнения, от двух до пяти, через запятую"
              className="flex-1 px-3 py-1.5 rounded-lg border border-line bg-surface text-[13px] focus-ring"
            />
            <button type="submit" className="btn">Сравнить</button>
          </form>
        </details>
      </section>
      {error && <p role="alert" className="card border-bad/30 bg-bad-soft px-4 py-3 text-bad text-[13px]">{error}</p>}

      {!data && (
        <div className="grid grid-cols-1 lg:grid-cols-[0.85fr_1.15fr] gap-4">
          <div className="card p-5">
            <div className="text-[15px] font-semibold">Подборка из рейтинга</div>
            <p className="text-muted text-[13px] mt-1.5">
              {names.length === 1
                ? `Добавьте второй проект к ${names[0]} одним нажатием или укажите его в поле выше.`
                : "Выберите пару из каталога или укажите от двух до пяти проектов в формате org/slug."}
            </p>
            <Link href="/?compare=1#catalog-results" className="btn mt-4">
              Открыть каталог
            </Link>
          </div>
          <div className="card p-5">
            <div className="text-[13px] text-muted mb-2">Репозитории из рейтинга</div>
            <div className="flex flex-wrap gap-2">
              {baseName &&
                suggestionOptions.map((r) => (
                  <Link key={r.id} href={compareHref([baseName, r.full_name])} className="chip focus-ring">
                    {names.length === 1 ? `+ ${r.full_name}` : `${baseName} + ${r.full_name}`}
                  </Link>
                ))}
            </div>
          </div>
        </div>
      )}

      {data && (
        <>
          <CompareSummary repos={data.repositories} />
          {commonBasis?.status === "ok" && commonBasis.different_coverage && (
            <section className="card p-4 sm:p-5" aria-label="Сравнение по общим категориям">
              <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-accent">Одинаковая база</div>
              <h2 className="mt-1 text-[16px] font-semibold">Что меняется, если сравнить только общие категории</h2>
              <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted">
                {commonBasis.categories.map((id) => CATEGORY_SHORT[id]).join(" · ")} — {commonBasis.weight_pct}% веса методики.
                {commonBasis.weight_pct < 50 ? " Общих данных мало: вывод предварительный." : " Каждый проект пересчитан по этому одинаковому набору."}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {data.repositories.map((repo) => (
                  <div key={repo.id} className="rounded-xl border border-line bg-surface px-3 py-2 text-[12.5px]">
                    <span className="text-muted break-all">{repo.full_name}</span>
                    <span className="ml-2 tabular-nums whitespace-nowrap" aria-label={`Обычный Score ${repo.total}, по общим категориям ${commonBasis.scores[repo.id]}`}>
                      {repo.total} <span aria-hidden="true" className="text-muted">→</span>{" "}
                      <strong style={{ color: scoreColor(commonBasis.scores[repo.id]) }}>{commonBasis.scores[repo.id] ?? "—"}</strong>
                    </span>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-[11.5px] text-muted">Это дополнительный ракурс для выбранных проектов; их обычный Score в рейтинге не меняется.</p>
            </section>
          )}
          {commonBasis?.status === "unavailable" && (
            <p className="text-[12.5px] text-muted">Сравнение по общим категориям пока недоступно: {commonBasis.reason}</p>
          )}
          <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,440px)_minmax(0,1fr)] gap-6 items-start">
            <div className="card p-5 min-w-0">
              <div className="text-[13px] font-medium mb-1">Профиль категорий</div>
              <p className="text-[11.5px] text-muted mb-2">Выберите категорию, чтобы увидеть оценки. Пропуски данных не соединяются линией.</p>
              <div className="mx-auto max-w-[520px] overflow-hidden">
                <Radar items={data.repositories} size={360} />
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
                    <td className="text-muted" title="Доля веса категорий, для которых хватило данных; не вероятность точности Score">Охват данных</td>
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
