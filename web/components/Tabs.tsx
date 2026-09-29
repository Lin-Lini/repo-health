"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

export function Tabs({ tabs }: { tabs: { id: string; label: string; content: React.ReactNode }[] }) {
  const [active, setActive] = useState(tabs[0]?.id);
  const baseId = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    const openCategory = () => {
      if (window.location.hash.startsWith("#metric-")) setActive("how");
    };
    const clickCategory = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest('a[href^="#metric-"]')) setActive("how");
    };
    openCategory();
    window.addEventListener("hashchange", openCategory);
    document.addEventListener("click", clickCategory);
    return () => {
      window.removeEventListener("hashchange", openCategory);
      document.removeEventListener("click", clickCategory);
    };
  }, []);

  useEffect(() => {
    if (active !== "how" || !window.location.hash.startsWith("#metric-")) return;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        block: "start",
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [active]);

  const selectByKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else return;
    event.preventDefault();
    setActive(tabs[next].id);
    buttons.current[next]?.focus();
  };

  const selected = tabs.find((tab) => tab.id === active) ?? tabs[0];
  return (
    <div>
      <div role="tablist" aria-label="Подробности анализа" className="flex gap-1 mb-4 p-1 rounded-xl bg-surface-2 border border-line w-fit max-w-full overflow-x-auto">
        {tabs.map((t, index) => (
          <button
            key={t.id}
            ref={(node) => { buttons.current[index] = node; }}
            id={`${baseId}-tab-${t.id}`}
            role="tab"
            aria-selected={selected?.id === t.id}
            aria-controls={`${baseId}-panel`}
            tabIndex={selected?.id === t.id ? 0 : -1}
            type="button"
            onClick={() => setActive(t.id)}
            onKeyDown={(event) => selectByKey(event, index)}
            className={`px-3.5 py-1.5 text-[13px] rounded-lg transition-colors shrink-0 focus-ring ${
              active === t.id ? "bg-surface text-ink font-medium shadow-sm" : "text-muted hover:text-ink"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {selected && (
        <div key={selected.id} id={`${baseId}-panel`} role="tabpanel" aria-labelledby={`${baseId}-tab-${selected.id}`} className="analysis-tab-panel">
          {selected.content}
        </div>
      )}
    </div>
  );
}
