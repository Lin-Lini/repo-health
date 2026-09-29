"use client";

import { useState } from "react";

type Check = { id: string; title: string; status: "confirmed" | "review"; claim: string; observation: string; url: string };
type Result = { status: "ready" | "unavailable"; detail?: string; readme_url?: string; checks?: Check[]; review_count?: number; note?: string };

export function ReadmeCheck({ org, slug }: { org: string; slug: string }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  async function load() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`/api/v1/repos/${encodeURIComponent(org)}/${encodeURIComponent(slug)}/readme-check`, {
        cache: "no-store", credentials: "same-origin",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      setResult((await response.json()) as Result);
    } catch {
      setError("Не удалось проверить README. Попробуйте позже.");
    } finally {
      setBusy(false);
    }
  }

  return <details className="card readme-check p-4 sm:p-5">
    <summary className="flex cursor-pointer list-none items-center justify-between gap-3 focus-ring [&::-webkit-details-marker]:hidden">
      <span>
        <span className="font-semibold text-[15px]">README и факты репозитория</span>
        <span className="mt-1 block text-[12px] text-muted">Сверка заявлений о тестах, CI и лицензии с сохранённым снимком</span>
      </span>
      <span aria-hidden="true" className="ai-summary-icon text-xl text-accent">+</span>
    </summary>
    <div className="mt-4 border-t border-line pt-4 text-[13px]">
      {!result && <button type="button" className="btn" onClick={load} disabled={busy}>
        {busy ? "Сверяем README…" : "Проверить README"}
      </button>}
      {error && <p role="alert" className="mt-3 text-bad">{error}</p>}
      {result?.status === "unavailable" && <p className="text-muted">{result.detail}</p>}
      {result?.status === "ready" && <div className="ai-summary-result space-y-3">
        <p className="font-medium">
          {result.checks?.length
            ? result.review_count
              ? `Есть расхождения для ручной проверки: ${result.review_count}` : "Проверенные утверждения совпали с сохранёнными фактами"
            : "В README не найдено явных утверждений, которые можно сверить с сохранёнными фактами."}
        </p>
        {!!result.checks?.length && <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {result.checks.map((check) => <li key={check.id} className="ai-summary-fact">
            <span className={`text-[10px] font-semibold uppercase tracking-[0.08em] ${check.status === "review" ? "text-warn" : "text-good"}`}>
              {check.status === "review" ? "Проверить вручную" : "Совпадает"}
            </span>
            <h3 className="mt-1 font-semibold">{check.title}</h3>
            <p className="mt-1 text-muted">{check.claim}</p>
            <p className="mt-1">{check.observation}</p>
            <a href={check.url} className="link mt-2 inline-flex" target="_blank" rel="noreferrer">Открыть основание ↗</a>
          </li>)}
        </ul>}
        {result.readme_url && <a className="link inline-flex" href={result.readme_url} target="_blank" rel="noreferrer">Открыть README ↗</a>}
        <p className="text-[11.5px] text-muted">{result.note}</p>
      </div>}
    </div>
  </details>;
}
