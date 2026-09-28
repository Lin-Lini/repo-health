import { CATEGORY_ORDER, CATEGORY_SHORT, type RepoSummary } from "@/lib/api";

export const SERIES_COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)"];

const RINGS = [20, 40, 60, 80, 100];

/**
 * Радар сравнения категорий.
 *
 * Главное правило: категория без данных не рисуется нулём — иначе отсутствие данных выглядит
 * как провал. Вершина по такой оси не ставится, фигура замыкается через соседние оси, а участок,
 * перекинутый через пропуск, рисуется пунктиром. Сама ось при этом помечается серым.
 */
export function Radar({ items, size = 380 }: { items: RepoSummary[]; size?: number }) {
  // Поля вокруг сетки нужны, чтобы подписи осей не обрезались краем svg
  const padX = 62;
  const padY = 16;
  const cx = size / 2;
  const cy = size / 2;
  const radius = size * 0.42;
  const labelRadius = radius + 22;
  const axes = CATEGORY_ORDER;

  const angle = (i: number) => (Math.PI * 2 * i) / axes.length - Math.PI / 2;
  const at = (i: number, value: number, r = radius) => {
    const a = angle(i);
    const rr = (value / 100) * r;
    return [cx + rr * Math.cos(a), cy + rr * Math.sin(a)] as const;
  };

  const series = items.map((repo, idx) => {
    const values = axes.map((id) => {
      const c = repo.categories?.[id];
      return c && c.status === "ok" && c.score !== null ? (c.score as number) : null;
    });
    return { repo, values, color: SERIES_COLORS[idx % SERIES_COLORS.length] };
  });

  const missingEverywhere = axes.map((_, i) => series.every((s) => s.values[i] === null));

  return (
    <svg
      viewBox={`${-padX} ${-padY} ${size + padX * 2} ${size + padY * 2}`}
      className="w-full h-auto"
      role="img"
      aria-label="Сравнение репозиториев по категориям состояния"
    >
      {RINGS.map((level) => (
        <polygon
          key={level}
          points={axes.map((_, i) => at(i, level).join(",")).join(" ")}
          fill={level === 100 ? "var(--surface)" : "none"}
          stroke="var(--line)"
          strokeWidth={level === 100 ? 1.2 : 0.8}
        />
      ))}

      {axes.map((id, i) => {
        const [x, y] = at(i, 100);
        return (
          <line
            key={`spoke-${id}`}
            x1={cx}
            y1={cy}
            x2={x}
            y2={y}
            stroke="var(--line)"
            strokeWidth="0.8"
            strokeDasharray={missingEverywhere[i] ? "3 3" : undefined}
          />
        );
      })}

      {/* Подписи шкалы ставим по горизонтали вправо: там нет осей и они не налезают на названия категорий */}
      {[50, 100].map((level) => (
        <text key={level} x={cx + (radius * level) / 100 - 2} y={cy - 4} fontSize="9.5" fill="var(--none)" textAnchor="middle">
          {level}
        </text>
      ))}

      {series.map(({ repo, values, color }) => {
        const present = values.map((v, i) => (v === null ? null : { i, v })).filter(Boolean) as { i: number; v: number }[];
        if (present.length === 0) return null;
        const pts = present.map((p) => at(p.i, p.v));
        const area = pts.map((p, k) => `${k === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ") + " Z";
        return (
          <g key={repo.id}>
            {present.length >= 3 && <path d={area} fill={color} fillOpacity="0.1" />}
            {present.map((p, k) => {
              const next = present[(k + 1) % present.length];
              if (present.length < 2) return null;
              const [x1, y1] = at(p.i, p.v);
              const [x2, y2] = at(next.i, next.v);
              // Если между осями есть пропущенная — участок бридж, рисуем пунктиром
              const step = (next.i - p.i + axes.length) % axes.length;
              const bridged = step > 1;
              return (
                <line
                  key={`${repo.id}-${p.i}`}
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={color}
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeDasharray={bridged ? "4 4" : undefined}
                  opacity={bridged ? 0.5 : 1}
                />
              );
            })}
            {present.map((p) => {
              const [x, y] = at(p.i, p.v);
              return (
                <circle key={`${repo.id}-dot-${p.i}`} cx={x} cy={y} r="3.2" fill={color} stroke="var(--surface)" strokeWidth="1.2">
                  <title>{`${repo.full_name} · ${CATEGORY_SHORT[axes[p.i]]}: ${p.v}`}</title>
                </circle>
              );
            })}
          </g>
        );
      })}

      {axes.map((id, i) => {
        const a = angle(i);
        const x = cx + labelRadius * Math.cos(a);
        const y = cy + labelRadius * Math.sin(a);
        const anchor = Math.abs(Math.cos(a)) < 0.3 ? "middle" : Math.cos(a) > 0 ? "start" : "end";
        return (
          <g key={`label-${id}`}>
            <text
              x={x}
              y={y}
              textAnchor={anchor}
              dominantBaseline="middle"
              fontSize="11.5"
              fill={missingEverywhere[i] ? "var(--none)" : "var(--ink)"}
            >
              {CATEGORY_SHORT[id]}
            </text>
            {missingEverywhere[i] && (
              <text x={x} y={y + 12} textAnchor={anchor} dominantBaseline="middle" fontSize="9.5" fill="var(--none)">
                нет данных
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
