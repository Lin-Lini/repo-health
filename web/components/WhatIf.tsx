"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE, CATEGORY_SHORT, scoreColor, type Recommendation } from "@/lib/api";

type Simulated = { base: { total: number | null }; simulated: { total: number | null; categories: Record<string, number | null> }; delta: number | null; comparable: boolean; reason: string | null };

const SEVERITY: Record<string, { color: string; pill: string }> = {
  critical: { color: "var(--bad)", pill: "bg-bad-soft text-bad border-bad/20" },
  high: { color: "var(--warn)", pill: "bg-warn-soft text-warn border-warn/25" },
  medium: { color: "var(--warn)", pill: "bg-warn-soft text-warn border-warn/20" },
  low: { color: "var(--accent)", pill: "bg-accent-soft text-accent border-accent/15" },
};

export function Recommendations({ org, slug, items, total, missingCategories = 0 }: {
  org: string;
  slug: string;
  items: Recommendation[];
  total: number | null;
  missingCategories?: number;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [sim, setSim] = useState<Simulated | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selectedRef = useRef<string[]>([]);
  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => activeRequest.current?.abort(), []);

  async function toggle(ruleId: string) {
    const next = selectedRef.current.includes(ruleId)
      ? selectedRef.current.filter((x) => x !== ruleId)
      : [...selectedRef.current, ruleId];
    selectedRef.current = next;
    setSelected(next);
    setError(null);
    activeRequest.current?.abort();
    activeRequest.current = null;
    setSim(null);
    if (next.length === 0) {
      setBusy(false);
      return;
    }
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/v1/repos/${org}/${slug}/whatif`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rule_ids: next }),
        signal: controller.signal,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result = (await res.json()) as Simulated;
      if (activeRequest.current === controller) setSim(result);
    } catch (e) {
      if (!controller.signal.aborted && activeRequest.current === controller) {
        setError(e instanceof Error ? e.message : "ошибка запроса");
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null;
        setBusy(false);
      }
    }
  }

  if (items.length === 0) {
    return (
      <div className="card p-6 text-center">
        <div className="text-[15px] font-medium">{total === null ? "Рекомендации появятся после анализа" : "Приоритетных действий пока нет"}</div>
        {total !== null && (
          <p className="text-muted text-[13px] mt-1">
            По текущим правилам не найдено приоритетных действий.
            {missingCategories > 0 && ` ${missingCategories} ${missingCategories === 1 ? "категория осталась" : missingCategories < 5 ? "категории остались" : "категорий осталось"} без оценки — вывод не охватывает их.`}
          </p>
        )}
      </div>
    );
  }

  const simulatedTotal = sim?.comparable ? sim.simulated.total : null;

  return (
    <div className="space-y-3">
      <div className="card whatif-summary sticky top-[62px] z-20">
        <div className="whatif-summary-copy">
          <div className="text-[13px] font-medium">Симуляция исправлений</div>
          <div className="text-[12.5px] text-muted mt-1 leading-relaxed">
            Отметьте рекомендации — Score пересчитается по той же методике, что и основная оценка.
          </div>
        </div>
        <div className="whatif-summary-scores">
          <div className="text-right">
            <div className="text-[11.5px] text-muted">сейчас</div>
            <div className="text-[22px] font-bold tabular-nums leading-tight" style={{ color: scoreColor(total) }}>
              {total ?? "—"}
            </div>
          </div>
          <div className="text-none text-[16px]">→</div>
          <div className="text-right" aria-live="polite" aria-atomic="true">
            <div className="text-[11.5px] text-muted">
              {busy ? "считаем…" : sim && !sim.comparable ? "нужны новые данные" : selected.length ? `после ${selected.length} исправлений` : "станет"}
            </div>
            <div key={`${selected.length}-${simulatedTotal ?? "pending"}`} className="whatif-score text-[22px] font-bold tabular-nums leading-tight" style={{ color: scoreColor(simulatedTotal) }}>
              {selected.length ? simulatedTotal ?? "—" : total ?? "—"}
            </div>
          </div>
          {sim?.delta !== null && sim?.delta !== undefined ? <div className="pill bg-good-soft text-good border-good/20 text-[13px] font-semibold">{sim.delta > 0 ? "+" : ""}{sim.delta}</div> : null}
          {selected.length > 0 && (
            <button
              type="button"
              onClick={() => {
                activeRequest.current?.abort();
                activeRequest.current = null;
                selectedRef.current = [];
                setSelected([]);
                setSim(null);
                setBusy(false);
                setError(null);
              }}
              className="text-[12.5px] text-muted hover:text-ink underline"
            >
              сбросить
            </button>
          )}
        </div>
      </div>
      {sim?.reason && <p className="text-muted text-[12.5px] px-1">{sim.reason}</p>}
      {error && <div className="text-bad text-[12.5px]">Не удалось пересчитать: {error}</div>}

      {items.map((r, i) => {
        const on = selected.includes(r.rule_id);
        const factEvidence = r.evidence.filter((e) => e.key !== "страница в SourceCraft");
        const sourcePage = r.evidence.find((e) => e.key === "страница в SourceCraft");
        return (
          <div
            key={r.rule_id}
            className={`card p-4 ${on ? "ring-2 ring-accent-soft" : ""}`}
            style={{ borderLeft: `3px solid ${SEVERITY[r.severity]?.color ?? "var(--line)"}` }}
          >
            <div className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={on}
                disabled={r.rule_id.startsWith("evidence.")}
                title={r.rule_id.startsWith("evidence.") ? "Результат сбора данных нельзя предсказать" : undefined}
                onChange={() => toggle(r.rule_id)}
                className="mt-1 size-4 accent-[var(--accent)] cursor-pointer"
                aria-label={`Считать выполненным: ${r.title}`}
              />
              <div className="min-w-0 flex-1">
                <h3 className="font-semibold text-[14.5px]">
                  {i + 1}. {r.title}
                </h3>
                <div className="flex flex-wrap items-center gap-1.5 mt-2">
                  <span className={`pill ${SEVERITY[r.severity]?.pill ?? "bg-surface-2 text-muted border-line"}`}>{r.severity_title} приоритет</span>
                  <span className="pill bg-surface-2 text-muted border-line">{CATEGORY_SHORT[r.category] ?? r.category}</span>
                  <span className="pill bg-surface-2 text-muted border-line">трудоёмкость: {r.effort_title}</span>
                  {r.expected_delta !== null && (
                    <span className={`pill font-semibold ${r.expected_delta > 0 ? "bg-good-soft text-good border-good/20" : "bg-surface-2 text-muted border-line"}`}>
                      {r.expected_delta > 0 ? "+" : ""}
                      {r.expected_delta} к Score
                    </span>
                  )}
                </div>
                {r.delta_note && <p className="text-[12.5px] text-muted mt-1.5">{r.delta_note}</p>}
                <dl className="mt-3 space-y-1 text-[13px]">
                  <div>
                    <dt className="inline font-medium">Проблема. </dt>
                    <dd className="inline text-ink/90">{r.problem}</dd>
                  </div>
                  <div>
                    <dt className="inline font-medium">Почему важно. </dt>
                    <dd className="inline text-ink/90">{r.why}</dd>
                  </div>
                  <div>
                    <dt className="inline font-medium">Что сделать. </dt>
                    <dd className="inline text-ink/90">{r.action}</dd>
                  </div>
                </dl>
                {(factEvidence.length > 0 || sourcePage) && (
                  <div className="text-[12px] text-muted mt-2">
                    {factEvidence.length > 0 && <>Основание: </>}
                    {factEvidence.map((e, idx) => (
                      <span key={`${e.key}-${idx}`}>
                        {idx > 0 && ", "}
                        {e.url ? (
                          <a className="link" href={e.url} target="_blank" rel="noreferrer">
                            {e.key}
                          </a>
                        ) : (
                          e.key
                        )}
                      </span>
                    ))}
                    {sourcePage?.url && <a className="link ml-2" href={sourcePage.url} target="_blank" rel="noreferrer">Где исправить ↗</a>}
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
