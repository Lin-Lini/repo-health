"use client";

import { useState } from "react";
import { CATEGORY_ORDER, CATEGORY_SHORT, type RepoSummary } from "@/lib/api";
import { SERIES_COLORS } from "@/lib/chartColors";

const RINGS = [20, 40, 60, 80, 100];

/**
 * Радар сравнения категорий.
 *
 * Главное правило: категория без данных не рисуется нулём — иначе отсутствие данных выглядит
 * как провал. Вершина по такой оси не ставится, фигура замыкается через соседние оси, а участок,
 * перекинутый через пропуск, рисуется пунктиром. Сама ось при этом помечается серым.
 */
export function Radar({ items, size = 380 }: { items: RepoSummary[]; size?: number }) {
  const [active, setActive] = useState<{ repoId: string; categoryIndex: number } | null>(null);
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
  const hoveredSeries = active ? series.find((s) => s.repo.id === active.repoId) : null;
  const hoveredValue = active && hoveredSeries ? hoveredSeries.values[active.categoryIndex] : null;
  const categoryBest = active ? Math.max(...series.map((s) => s.values[active.categoryIndex] ?? -1)) : null;
  const gapToBest = hoveredValue !== null && categoryBest !== null ? Math.max(0, categoryBest - hoveredValue) : null;
  const comparison = gapToBest !== null && gapToBest < 0.05 ? "Лидер этой категории" : `До лидера: ${gapToBest?.toFixed(1)}`;

  const describePoint = (repo: RepoSummary, categoryIndex: number, score: number) => {
    const best = Math.max(...series.map((s) => s.values[categoryIndex] ?? -1));
    const gap = best - score;
    return `${repo.full_name}, ${CATEGORY_SHORT[axes[categoryIndex]]}: ${score} из 100; ${gap < 0.05 ? "лидер категории" : `до лидера ${gap.toFixed(1)}`}`;
  };

  return (
    <div className="relative">
    <svg
      viewBox={`${-padX} ${-padY} ${size + padX * 2} ${size + padY * 2}`}
      className="w-full h-auto"
      role="group"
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
            stroke={active?.categoryIndex === i ? "var(--accent)" : "var(--line)"}
            strokeWidth={active?.categoryIndex === i ? 1.5 : 0.8}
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
          <g key={repo.id} className="radar-series" opacity={active && active.repoId !== repo.id ? 0.23 : 1}>
            {present.length >= 3 && <path d={area} fill={color} fillOpacity={active?.repoId === repo.id ? 0.2 : 0.1} pointerEvents="none" />}
            {present.map((p, k) => {
              const next = present[(k + 1) % present.length];
              if (present.length < 2) return null;
              const [x1, y1] = at(p.i, p.v);
              const [x2, y2] = at(next.i, next.v);
              // Если между осями есть пропущенная — участок бридж, рисуем пунктиром
              const step = (next.i - p.i + axes.length) % axes.length;
              const bridged = step > 1;
              return (
                <g key={`${repo.id}-${p.i}`}>
                  <line
                    x1={x1} y1={y1} x2={x2} y2={y2}
                    stroke="transparent" strokeWidth="13" pointerEvents="stroke"
                    onPointerEnter={() => setActive({ repoId: repo.id, categoryIndex: p.i })}
                    onPointerLeave={(event) => { if (event.pointerType !== "touch") setActive(null); }}
                  />
                <line
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={color}
                  strokeWidth={active?.repoId === repo.id ? 3.5 : 2}
                  strokeLinecap="round"
                  strokeDasharray={bridged ? "4 4" : undefined}
                  opacity={bridged ? 0.5 : 1}
                  pointerEvents="none"
                />
                </g>
              );
            })}
            {present.map((p) => {
              const [x, y] = at(p.i, p.v);
              return (
                <g key={`${repo.id}-dot-${p.i}`}>
                  {active?.repoId === repo.id && active.categoryIndex === p.i && (
                    <circle cx={x} cy={y} r="9" fill="none" stroke={color} strokeWidth="1.5" opacity="0.8" pointerEvents="none" />
                  )}
                  <circle cx={x} cy={y} r={active?.repoId === repo.id ? 4.6 : 3.2} fill={color} stroke="var(--surface)" strokeWidth="1.2" pointerEvents="none" />
                  <circle
                    cx={x} cy={y} r="11" fill="transparent" className="cursor-pointer"
                    role="button" tabIndex={0} aria-label={describePoint(repo, p.i, p.v)}
                    onPointerEnter={() => setActive({ repoId: repo.id, categoryIndex: p.i })}
                    onPointerLeave={(event) => { if (event.pointerType !== "touch") setActive(null); }}
                    onFocus={() => setActive({ repoId: repo.id, categoryIndex: p.i })}
                    onBlur={() => setActive(null)}
                    onClick={() => setActive({ repoId: repo.id, categoryIndex: p.i })}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        setActive({ repoId: repo.id, categoryIndex: p.i });
                      } else if (event.key === "Escape") {
                        setActive(null);
                      }
                    }}
                  />
                </g>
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
    {active && hoveredSeries && hoveredValue !== null && (
      <div className="radar-tooltip" aria-hidden="true">
        <div className="flex items-center gap-1.5 font-medium truncate">
          <span className="h-2 w-2 rounded-full shrink-0" style={{ background: hoveredSeries.color }} />
          <span className="truncate">{hoveredSeries.repo.full_name}</span>
        </div>
        <div className="mt-1 text-muted">{CATEGORY_SHORT[axes[active.categoryIndex]]}: <span className="font-semibold text-ink">{hoveredValue}/100</span></div>
        <div className="text-accent">{comparison}</div>
      </div>
    )}
    </div>
  );
}
