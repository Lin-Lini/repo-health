"use client";

import { useState } from "react";

interface CategoryWeight {
  id: string;
  title: string;
  weight: number;
}

const EXAMPLE_CATEGORIES = new Set(["code_health", "activity", "docs"]);

export function ConfidenceExplorer({ categories }: { categories: CategoryWeight[] }) {
  const [available, setAvailable] = useState<Set<string>>(() => new Set(
    categories.filter((category) => EXAMPLE_CATEGORIES.has(category.id)).map((category) => category.id),
  ));
  const totalWeight = categories.reduce((sum, category) => sum + category.weight, 0);
  const availableWeight = categories.reduce((sum, category) => sum + (available.has(category.id) ? category.weight : 0), 0);
  const confidence = totalWeight > 0 ? Math.round((availableWeight / totalWeight) * 100) : 0;

  function toggle(id: string) {
    setAvailable((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="method-explorer rounded-2xl border border-line bg-surface-2 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-accent">Попробуйте сами</div>
          <h3 className="mt-1 text-[16px] font-semibold">Какие категории проверены полностью?</h3>
          <p className="mt-1 text-[12.5px] text-muted">Нажмите на категорию: так меняется охват оценки. Это учебный пример, не анализ проекта.</p>
        </div>
        <div className="rounded-xl border border-line bg-surface px-4 py-2 text-right shadow-sm" aria-live="polite" aria-atomic="true">
          <div className="text-[26px] font-bold leading-none tabular-nums text-accent">{confidence}%</div>
          <div className="mt-1 text-[11px] text-muted">охват данных</div>
        </div>
      </div>
      <div className="mt-5 flex h-3 overflow-hidden rounded-full bg-surface border border-line" role="img" aria-label={`Охват данных оценки: ${confidence}%`}>
        {categories.map((category) => (
          <span
            key={category.id}
            className={`method-explorer-segment ${available.has(category.id) ? "is-available" : ""}`}
            style={{ width: `${totalWeight > 0 ? (category.weight / totalWeight) * 100 : 0}%` }}
          />
        ))}
      </div>
      <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {categories.map((category) => {
          const selected = available.has(category.id);
          return (
            <button
              key={category.id}
              type="button"
              aria-pressed={selected}
              onClick={() => toggle(category.id)}
              className={`method-explorer-choice focus-ring ${selected ? "is-available" : ""}`}
            >
              <span className="min-w-0 truncate">{category.title}</span>
              <span className="shrink-0 font-semibold tabular-nums">{category.weight}%</span>
            </button>
          );
        })}
      </div>
      <p className="mt-4 text-[12.5px] text-muted">
        В этом примере все проверки выбранной категории известны, а остальные неизвестны. Процент показывает полноту данных, а не качество проекта.
      </p>
    </div>
  );
}
