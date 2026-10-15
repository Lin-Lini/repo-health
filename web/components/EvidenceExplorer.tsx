"use client";

import { useState } from "react";

export function EvidenceExplorer({ categories, required, threshold }: {
  categories: { id: string; title: string; weight: number }[]; required: string[]; threshold: number;
}) {
  const [known, setKnown] = useState(new Set(["docs"]));
  const [critical, setCritical] = useState(false);
  const weight = categories.reduce((sum, c) => sum + c.weight, 0);
  const coverage = categories.reduce((sum, c) => sum + (known.has(c.id) ? c.weight : 0), 0) / weight;
  const cap = critical && known.has("security") ? 49 : 100;
  const lower = Math.min(cap, 80 * coverage);
  const upper = Math.min(cap, 80 * coverage + 100 * (1 - coverage));
  const eligible = coverage >= threshold && known.size >= 3 && required.every(id => known.has(id));
  return <div id="confidence" className="card p-5 space-y-4">
    <h2 className="text-xl font-semibold">Как охват влияет на оценку</h2>
    <p className="text-sm text-muted">Выберите категории с доступными данными. В этом примере каждая известная категория оценена на 80 баллов; доступность отдельных проверок учитывается в карточке проекта.</p>
    <div className="grid sm:grid-cols-3 gap-2">{categories.map(c => <button key={c.id} aria-pressed={known.has(c.id)}
      className={`btn p-3 ${known.has(c.id) ? "bg-accent-soft text-accent" : "text-muted"}`}
      onClick={() => setKnown(prev => { const next = new Set(prev); if (next.has(c.id)) next.delete(c.id); else next.add(c.id); return next; })}>
      {known.has(c.id) ? "✓ " : "? "}{c.title} · {c.weight}%
    </button>)}</div>
    <label className="flex gap-2 items-center text-sm"><input type="checkbox" checked={critical} onChange={e => setCritical(e.target.checked)} />В проверке безопасности есть critical-находка</label>
    <div className="grid sm:grid-cols-3 gap-4 bg-surface-2 rounded-xl p-4" aria-live="polite">
      <div><div className="text-xs text-muted">Диапазон</div><div className="text-3xl font-semibold tabular-nums">{lower.toFixed(1)}–{upper.toFixed(1)}</div></div>
      <div><div className="text-xs text-muted">Охват</div><div className="text-3xl font-semibold">{(100 * coverage).toFixed(0)}%</div></div>
      <div><div className="text-xs text-muted">Общий рейтинг</div><div className="text-xl font-semibold">{eligible ? `${lower.toFixed(1)} подтверждено` : "Недостаточно данных"}</div></div>
    </div>
    <p className="text-sm text-muted">Недоступные проверки расширяют диапазон оценки. Подтверждённые критические риски ограничивают общий результат.</p>
  </div>;
}
