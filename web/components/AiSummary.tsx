"use client";

import { useState } from "react";

type Summary = {
  status: "ready" | "pending" | "unavailable";
  source?: "yandexgpt" | "rules";
  headline?: string;
  interpretation?: string;
  note?: string;
  detail?: string;
  items?: { id: string; kind: string; text: string; evidence_url: string }[];
};

export function AiSummary({ org, slug }: { org: string; slug: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Summary | null>(null);
  const [error, setError] = useState("");

  async function load() {
    setBusy(true);
    setError("");
    try {
      for (let attempt = 0; attempt < 10; attempt++) {
        const response = await fetch(`/api/v1/repos/${encodeURIComponent(org)}/${encodeURIComponent(slug)}/ai-summary`, {
          method: "POST", credentials: "same-origin", cache: "no-store",
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = (await response.json()) as Summary;
        if (data.status !== "pending") {
          setResult(data);
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
      throw new Error("Сводка формируется дольше обычного. Попробуйте ещё раз.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось загрузить сводку.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="card ai-summary p-4 sm:p-5" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer list-none flex items-center justify-between gap-3 focus-ring [&::-webkit-details-marker]:hidden">
        <span>
          <span className="font-semibold text-[15px]">Разбор состояния репозитория</span>
          <span className="block text-muted text-[12px] mt-1">Понятное объяснение оценки, приоритеты и ссылки на исходные факты</span>
        </span>
        <span aria-hidden="true" className="ai-summary-icon text-accent text-xl">+</span>
      </summary>
      <div className="ai-summary-body border-t border-line mt-4 pt-4">
        {!result && <button type="button" className="btn btn-primary" onClick={load} disabled={busy}>
          {busy ? "Готовим разбор…" : "Подготовить разбор"}
        </button>}
        {error && <p role="alert" className="text-bad text-[12.5px] mt-3">{error}</p>}
        {result?.status === "unavailable" && <p className="text-muted text-[13px]">{result.detail}</p>}
        {result?.status === "ready" && <div className="ai-summary-result space-y-4 text-[13px]">
          <div className="flex flex-wrap items-center gap-2">
            <strong className="text-ink">{result.headline}</strong>
            <span className="pill bg-accent-soft text-accent border-accent/20 text-[11px]">
              {result.source === "yandexgpt" ? "YandexGPT" : "По правилам"}
            </span>
          </div>
          <p className="ai-summary-interpretation">{result.interpretation}</p>
          <div>
            <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">Факты и ближайшие шаги</p>
            <ul className="grid gap-2 sm:grid-cols-2">
              {result.items?.map((item) => <li key={item.id} className="ai-summary-fact">
                <span className="block text-[10px] font-semibold uppercase tracking-[0.08em] text-accent">
                  {item.kind === "action" ? "Что сделать" : item.kind === "risk" ? "Риск" : item.kind === "strength" ? "Сильная сторона" : item.kind === "limitation" ? "Ограничение" : "Наблюдение"}
                </span>
                <p className="mt-1 leading-relaxed">{item.text}</p>
                <a className="link mt-2 inline-flex" href={item.evidence_url}
                  target={item.evidence_url.startsWith("https://sourcecraft.dev/") ? "_blank" : undefined}
                  rel="noreferrer">Проверить основание ↗</a>
              </li>)}
            </ul>
          </div>
          <p className="text-muted text-[11.5px]">{result.note}</p>
        </div>}
      </div>
    </details>
  );
}
