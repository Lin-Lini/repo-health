"use client";

import Link from "next/link";
import { useEffect } from "react";
import { setCompareSelection, useCompareSelection } from "@/lib/compareSelection";

export function CompareSelectionSync({ names }: { names: string[] }) {
  useEffect(() => { setCompareSelection(names); }, [names]);
  return null;
}

export function CompareToggle({ name, available, compact = false }: { name: string; available: boolean; compact?: boolean }) {
  const { names, toggle } = useCompareSelection();
  const checked = names.includes(name);
  const disabled = !checked && (!available || names.length >= 5);
  const reason = !available ? "Сначала нужен рассчитанный Score" : names.length >= 5 ? "Можно выбрать не больше пяти" : undefined;
  return compact ? (
    <button
      type="button"
      className={`btn w-full justify-center ${checked ? "border-accent text-accent bg-accent-soft" : ""}`}
      aria-pressed={checked}
      disabled={disabled}
      title={reason}
      onClick={() => toggle(name)}
    >
      {checked ? "✓ Добавлен к сравнению" : "Добавить к сравнению"}
    </button>
  ) : (
    <input
      type="checkbox"
      className="compare-checkbox focus-ring"
      aria-label={`${checked ? "Убрать из сравнения" : "Добавить к сравнению"} ${name}`}
      checked={checked}
      disabled={disabled}
      title={reason}
      onChange={() => toggle(name)}
    />
  );
}

export function CompareTray() {
  const { names, remove, clear } = useCompareSelection();
  const ready = names.length >= 2;
  const href = `/compare?${new URLSearchParams({ repos: names.join(", ") }).toString()}`;
  return (
    <aside className="compare-tray card" data-open={names.length > 0} aria-label="Выбранные репозитории для сравнения" inert={names.length === 0}>
      <div className="compare-tray-head">
        <div>
          <strong>Сравнение</strong>
          <span className="text-muted ml-2">{names.length} из 5</span>
        </div>
        <button type="button" onClick={clear} className="text-[12px] text-muted hover:text-ink focus-ring rounded">Очистить</button>
      </div>
      <div className="compare-tray-items">
        {names.map((name) => (
          <button key={name} type="button" className="compare-tray-chip focus-ring" onClick={() => remove(name)} aria-label={`Убрать ${name} из сравнения`} title="Убрать из сравнения">
            <span className="truncate">{name}</span><span aria-hidden="true">×</span>
          </button>
        ))}
      </div>
      {ready ? <Link href={href} className="btn btn-primary justify-center shrink-0">Сравнить выбранные →</Link>
        : <span className="text-[12px] text-muted shrink-0">Выберите ещё один проект</span>}
    </aside>
  );
}
