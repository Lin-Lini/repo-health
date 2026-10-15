import type { Category } from "@/lib/api";
import { scoreColor } from "@/lib/api";
import { NoDataIcon, ScoreBar } from "./ScoreRing";

export function CategoryGrid({ categories, securityNote }: { categories: Category[]; securityNote?: string | null }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3.5">
      {categories.map((c) => {
        const ok = c.status === "ok" && c.score !== null;
        const gates = c.gates.filter((g) => g.applied);
        return (
          <a
            key={c.id}
            href={`#metric-${c.id}`}
            className={`card category-link p-4 focus-ring ${ok ? "" : "bg-surface-2"}`}
            aria-label={`${c.title}: ${ok ? `${c.lower ?? c.score}–${c.upper ?? c.score} из 100` : "нет данных"}. Открыть подробный расчёт`}
          >
            <div className="flex items-start justify-between gap-2">
              <span className={`text-[13px] font-medium leading-snug min-w-0 ${ok ? "text-ink" : "text-none"}`}>{c.title}</span>
              <span className="text-[11.5px] text-muted shrink-0">вес {Math.round(c.weight)}%</span>
            </div>
            {ok ? (
              <div className="text-[30px] font-bold leading-none tabular-nums tracking-tight mt-2 mb-2.5" style={{ color: scoreColor(c.score) }}>
                {c.lower != null && c.upper != null && c.upper !== c.lower ? `${c.lower}–${c.upper}` : c.score}
              </div>
            ) : (
              <div className="text-[15px] font-semibold text-none mt-3 mb-3 flex items-center gap-1.5">
                <NoDataIcon />
                {c.status === "not_applicable" ? "Не применимо" : c.lower != null ? `${c.lower}–${c.upper} · мало данных` : "Нет данных"}
              </div>
            )}
            <ScoreBar value={c.score} status={c.status} />
            {c.reason && <div className="text-[11.5px] text-muted mt-2 leading-snug">{c.reason}</div>}
            {c.id === "security" && securityNote && <div className="text-[11.5px] text-muted mt-2 leading-snug">{securityNote}</div>}
            {ok && gates.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {gates.map((g) => (
                  <span key={g.id} className="pill bg-bad-soft text-bad border-bad/20">
                    не выше {g.cap}: {g.title.toLowerCase()}
                  </span>
                ))}
              </div>
            )}
            {ok && c.modifiers.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {c.modifiers.map((mo) => (
                  <span key={mo.id} className="pill bg-warn-soft text-warn border-warn/20">
                    ×{mo.factor}: искусственная активность
                  </span>
                ))}
              </div>
            )}
            <span className="category-link-cue">Как посчитано <span aria-hidden="true">↗</span></span>
          </a>
        );
      })}
    </div>
  );
}
