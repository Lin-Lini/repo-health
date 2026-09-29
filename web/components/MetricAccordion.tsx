"use client";

import { useEffect, useState, type ReactNode } from "react";
import { scoreColor } from "@/lib/api";

export function MetricAccordion({
  id,
  title,
  score,
  weight,
  reason,
  children,
}: {
  id: string;
  title: string;
  score: number | null;
  weight: number;
  reason: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const anchor = `metric-${id}`;

  useEffect(() => {
    const openFromLink = () => {
      if (window.location.hash === `#${anchor}`) setOpen(true);
    };
    openFromLink();
    window.addEventListener("hashchange", openFromLink);
    return () => window.removeEventListener("hashchange", openFromLink);
  }, [anchor]);

  return (
    <div id={anchor} className="card metric-detail metric-accordion scroll-mt-24" data-open={open}>
      <button
        type="button"
        className="metric-accordion-toggle focus-ring"
        aria-expanded={open}
        aria-controls={`${anchor}-content`}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="metric-accordion-title">{title}</span>
        <span className="metric-accordion-meta">
          <span className="metric-accordion-score" style={{ color: scoreColor(score) }}>
            {score === null ? "нет данных" : `${score} / 100`}
          </span>
          <span className="metric-accordion-weight">вес {Math.round(weight)}%</span>
        </span>
        <span className="metric-accordion-icon" aria-hidden="true">+</span>
      </button>
      <div id={`${anchor}-content`} className="metric-accordion-panel" aria-hidden={!open} inert={!open}>
        <div className="metric-accordion-inner">
          {reason && <p className="metric-accordion-reason">{reason}</p>}
          {children}
        </div>
      </div>
    </div>
  );
}
