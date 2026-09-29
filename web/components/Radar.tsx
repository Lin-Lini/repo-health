"use client";

import Link from "next/link";
import { useState } from "react";
import { CATEGORY_ORDER, CATEGORY_SHORT, scoreColor, type RepoSummary } from "@/lib/api";
import { SERIES_COLORS } from "@/lib/chartColors";

const RINGS = [20, 40, 60, 80, 100];

/**
 * Радар сравнения категорий.
 *
 * Категория без данных не рисуется нулём. Через пропущенную ось линия не проводится:
 * такой мост выглядел бы как измерение там, где его не было.
 */
export function Radar({ items, size = 380 }: { items: RepoSummary[]; size?: number }) {
  const [hoveredPoint, setHoveredPoint] = useState<{ repoId: string; categoryIndex: number } | null>(null);
  const [hoveredRepoId, setHoveredRepoId] = useState<string | null>(null);
  const [selectedRepoId, setSelectedRepoId] = useState<string | null>(null);
  const [selectedCategoryIndex, setSelectedCategoryIndex] = useState<number | null>(null);
  const [view, setView] = useState<"radar" | "bars">("radar");
  const focusedRepoId = hoveredRepoId ?? selectedRepoId;
  const activeCategoryIndex = hoveredPoint?.categoryIndex ?? selectedCategoryIndex;

  const focusPoint = (repoId: string, categoryIndex: number) => {
    setHoveredRepoId(repoId);
    setHoveredPoint({ repoId, categoryIndex });
  };
  const clearHover = () => {
    setHoveredRepoId(null);
    setHoveredPoint(null);
  };
  const toggleSelection = (repoId: string) => {
    setSelectedRepoId((current) => (current === repoId ? null : repoId));
  };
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
  const activeBest = activeCategoryIndex !== null ? Math.max(...series.map((s) => s.values[activeCategoryIndex] ?? -1)) : -1;
  const focusedSeries = focusedRepoId ? series.find((s) => s.repo.id === focusedRepoId) : null;

  const describePoint = (repo: RepoSummary, categoryIndex: number, score: number) => {
    return `Сравнить категорию ${CATEGORY_SHORT[axes[categoryIndex]]}: ${repo.full_name}, ${score} из 100`;
  };

  return (
    <div className="relative">
    <div className="radar-view-switch" aria-label="Вид диаграммы">
      <button type="button" className="focus-ring" aria-pressed={view === "radar"} onClick={() => setView("radar")}>Радар</button>
      <button type="button" className="focus-ring" aria-pressed={view === "bars"} onClick={() => setView("bars")}>Столбцы</button>
    </div>
    <div className="radar-category-controls" aria-label="Выбрать категорию для сравнения">
      {axes.map((id, index) => (
        <button key={id} type="button" className="radar-category-button focus-ring" aria-pressed={selectedCategoryIndex === index}
          data-active={activeCategoryIndex === index}
          onClick={() => setSelectedCategoryIndex((current) => current === index ? null : index)}>
          {CATEGORY_SHORT[id]}
        </button>
      ))}
    </div>
    {view === "radar" ? <svg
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
            stroke="var(--line)"
            strokeWidth={0.8}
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
        return (
          <g
            key={repo.id}
            className="radar-series"
            data-focused={focusedRepoId === repo.id}
            opacity={focusedRepoId && focusedRepoId !== repo.id ? 0.18 : 1}
            style={{ filter: focusedRepoId === repo.id ? `drop-shadow(0 0 5px ${color})` : "none" }}
          >
            {present.map((p) => {
              const nextIndex = (p.i + 1) % axes.length;
              const nextValue = values[nextIndex];
              if (nextValue === null) return null;
              const [x1, y1] = at(p.i, p.v);
              const [x2, y2] = at(nextIndex, nextValue);
              return <path key={`${repo.id}-area-${p.i}`}
                d={`M${cx},${cy} L${x1},${y1} L${x2},${y2} Z`}
                fill={color} fillOpacity={focusedRepoId === repo.id ? 0.25 : 0.1}
                pointerEvents="fill"
                onPointerEnter={() => { setHoveredRepoId(repo.id); setHoveredPoint(null); }}
                onPointerLeave={(event) => { if (event.pointerType !== "touch") clearHover(); }} />;
            })}
            {present.map((p) => {
              const nextIndex = (p.i + 1) % axes.length;
              const nextValue = values[nextIndex];
              if (nextValue === null) return null;
              const [x1, y1] = at(p.i, p.v);
              const [x2, y2] = at(nextIndex, nextValue);
              return (
                <g key={`${repo.id}-${p.i}`}>
                  <line
                    x1={x1} y1={y1} x2={x2} y2={y2}
                    stroke="transparent" strokeWidth="13" pointerEvents="stroke"
                    onPointerEnter={() => focusPoint(repo.id, p.i)}
                    onPointerLeave={(event) => { if (event.pointerType !== "touch") clearHover(); }}
                  />
                <line
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={color}
                  strokeWidth={focusedRepoId === repo.id ? 3.5 : 2}
                  strokeLinecap="round"
                  pointerEvents="none"
                />
                </g>
              );
            })}
            {present.map((p) => {
              const [x, y] = at(p.i, p.v);
              return (
                <g key={`${repo.id}-dot-${p.i}`}>
                  {activeCategoryIndex === p.i && (
                    <circle cx={x} cy={y} r={hoveredPoint?.repoId === repo.id ? 10 : 8} fill="none" stroke={color} strokeWidth="1.5" opacity={hoveredPoint?.repoId === repo.id ? 0.9 : 0.55} pointerEvents="none" />
                  )}
                  <circle cx={x} cy={y} r={focusedRepoId === repo.id ? 4.6 : 3.2} fill={color} stroke="var(--surface)" strokeWidth="1.2" pointerEvents="none" />
                  <circle
                    cx={x} cy={y} r="11" fill="transparent" className="cursor-pointer"
                    role="button" tabIndex={0} aria-label={describePoint(repo, p.i, p.v)} aria-pressed={selectedCategoryIndex === p.i}
                    onPointerEnter={() => focusPoint(repo.id, p.i)}
                    onPointerLeave={(event) => { if (event.pointerType !== "touch") clearHover(); }}
                    onFocus={() => focusPoint(repo.id, p.i)}
                    onBlur={clearHover}
                    onClick={() => setSelectedCategoryIndex((current) => current === p.i ? null : p.i)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        setSelectedCategoryIndex((current) => current === p.i ? null : p.i);
                      } else if (event.key === "Escape") {
                        setSelectedCategoryIndex(null);
                        setSelectedRepoId(null);
                        clearHover();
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
    </svg> : <div className="radar-bars" aria-label="Сравнение категорий столбцами">
      {axes.map((id, categoryIndex) => (
        <div key={id} className="radar-bars-category" data-active={activeCategoryIndex === categoryIndex}>
          <button type="button" className="radar-bars-title focus-ring" onClick={() => setSelectedCategoryIndex((current) => current === categoryIndex ? null : categoryIndex)}>
            {CATEGORY_SHORT[id]}
          </button>
          {series.map(({ repo, values, color }) => {
            const value = values[categoryIndex];
            return <button key={repo.id} type="button" className="radar-bars-row focus-ring"
              data-muted={Boolean(focusedRepoId && focusedRepoId !== repo.id)}
              aria-label={`${repo.full_name}, ${CATEGORY_SHORT[id]}: ${value === null ? "нет данных" : `${value} из 100`}`}
              onPointerEnter={() => focusPoint(repo.id, categoryIndex)}
              onPointerLeave={(event) => { if (event.pointerType !== "touch") clearHover(); }}
              onFocus={() => focusPoint(repo.id, categoryIndex)} onBlur={clearHover}
              onClick={() => setSelectedCategoryIndex(categoryIndex)}>
              <span className="radar-legend-swatch" style={{ background: color }} />
              <span className="radar-bars-name" title={repo.full_name}>{repo.slug}</span>
              <span className="radar-bars-track">{value !== null && <span style={{ width: `${value}%`, background: color }} />}</span>
              <strong className="radar-bars-score">{value === null ? "—" : value}</strong>
            </button>;
          })}
        </div>
      ))}
    </div>}
    <div className="radar-insight">
      {activeCategoryIndex === null ? focusedSeries ? <div className="radar-focused-summary">
        <span className="radar-legend-swatch" style={{ background: focusedSeries.color }} />
        <strong className="truncate min-w-0">{focusedSeries.repo.full_name}</strong>
        <span className="text-muted shrink-0">{focusedSeries.values.filter((value) => value !== null).length} из {axes.length} категорий с данными</span>
      </div> : <span>Выберите категорию или наведите на фигуру проекта.</span> : (
        <>
          <div className="font-medium text-ink mb-1">{CATEGORY_SHORT[axes[activeCategoryIndex]]}</div>
          <div className="radar-category-values">
            {series.map(({ repo, values, color }) => {
              const value = values[activeCategoryIndex];
              const gap = value === null || activeBest < 0 ? null : Math.max(0, activeBest - value);
              return <div key={repo.id} className="radar-category-value" data-focused={focusedRepoId === repo.id}>
                <span className="radar-legend-swatch" style={{ background: color }} />
                <span className="truncate min-w-0">{repo.full_name}</span>
                <strong className="tabular-nums ml-auto shrink-0">{value === null ? "нет данных" : `${value}/100`}</strong>
                {gap !== null && gap > 0.05 && <span className="text-muted tabular-nums shrink-0">−{gap.toFixed(1)}</span>}
              </div>;
            })}
          </div>
        </>
      )}
    </div>
    <div className="radar-legend" aria-label="Выбор репозитория на диаграмме">
      {series.map(({ repo, color }) => (
        <div className="radar-legend-row" key={repo.id}>
          <button
            type="button"
            className="radar-legend-button focus-ring"
            data-focused={focusedRepoId === repo.id}
            data-muted={Boolean(focusedRepoId && focusedRepoId !== repo.id)}
            aria-pressed={selectedRepoId === repo.id}
            aria-label={`${selectedRepoId === repo.id ? "Снять выделение" : "Выделить"} ${repo.full_name} на диаграмме`}
            onPointerEnter={() => { setHoveredRepoId(repo.id); setHoveredPoint(null); }}
            onPointerLeave={(event) => { if (event.pointerType !== "touch") clearHover(); }}
            onFocus={() => setHoveredRepoId(repo.id)}
            onBlur={clearHover}
            onClick={() => toggleSelection(repo.id)}
            onKeyDown={(event) => { if (event.key === "Escape") { setSelectedRepoId(null); clearHover(); } }}
          >
            <span className="radar-legend-swatch" style={{ background: color }} />
            <span className="radar-legend-name">{repo.full_name}</span>
            <strong className="radar-legend-score" style={{ color: scoreColor(repo.total) }}>{repo.total ?? "—"}</strong>
          </button>
          <Link className="radar-legend-open focus-ring" href={`/repo/${repo.org}/${repo.slug}`} aria-label={`Открыть анализ ${repo.full_name}`} title="Открыть анализ">↗</Link>
        </div>
      ))}
    </div>
    </div>
  );
}
