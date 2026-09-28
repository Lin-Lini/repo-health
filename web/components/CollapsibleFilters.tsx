"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";

export function CollapsibleFilters({ activeFilters, sortLabel, children }: {
  activeFilters: number;
  sortLabel: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const rootRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    const closeOnOutsideClick = (event: PointerEvent) => {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    document.addEventListener("pointerdown", closeOnOutsideClick);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
      document.removeEventListener("pointerdown", closeOnOutsideClick);
    };
  }, [open]);

  return (
    <section ref={rootRef} className="filter-disclosure" aria-label="Поиск и фильтры каталога">
      <div>
        <button
          type="button"
          className="filter-toggle focus-ring"
          aria-label={open ? "Свернуть поиск и фильтры" : "Развернуть поиск и фильтры"}
          aria-expanded={open}
          aria-controls={panelId}
          title={`${open ? "Свернуть" : "Развернуть"} поиск и фильтры · ${sortLabel}${activeFilters > 0 ? ` · условий: ${activeFilters}` : ""}`}
          onClick={() => setOpen((value) => !value)}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" className="h-5 w-5">
            <path d="M4 7h16M7 12h10m-7 5h4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
            <circle cx="8" cy="7" r="2" fill="var(--surface)" stroke="currentColor" strokeWidth="1.5" />
            <circle cx="15" cy="12" r="2" fill="var(--surface)" stroke="currentColor" strokeWidth="1.5" />
          </svg>
          {activeFilters > 0 && <span className="filter-count" aria-hidden="true">{activeFilters}</span>}
        </button>
      </div>
      <div id={panelId} className="filter-panel card p-4 space-y-3" data-open={open} inert={!open}>
        {children}
      </div>
    </section>
  );
}
