"use client";

import { useEffect, useRef, useState } from "react";
import type { Fact } from "@/lib/api";

function FactValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span className="text-none">—</span>;
  if (typeof value === "boolean") return <>{value ? "да" : "нет"}</>;
  if (typeof value === "object") return <code className="font-mono">{JSON.stringify(value)}</code>;
  return <>{String(value)}</>;
}

function FactRow({ fact, expanded, onToggle }: { fact: Fact; expanded: boolean; onToggle: () => void }) {
  const nameRef = useRef<HTMLSpanElement>(null);
  const valueRef = useRef<HTMLDivElement>(null);
  const sourceRef = useRef<HTMLDivElement>(null);
  const [isLong, setIsLong] = useState(false);

  useEffect(() => {
    if (expanded) return;
    const cells = [nameRef.current, valueRef.current, sourceRef.current].filter((cell) => cell !== null);
    const measure = () => setIsLong(cells.some((cell) => cell.scrollWidth > cell.clientWidth + 1));
    const observer = new ResizeObserver(measure);
    cells.forEach((cell) => observer.observe(cell));
    window.addEventListener("resize", measure);
    measure();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [expanded, fact, isLong]);

  return <tr data-expanded={expanded}>
    <td>
      {isLong ? <button type="button" className="facts-toggle focus-ring" aria-expanded={expanded}
        aria-label={`${expanded ? "Свернуть" : "Показать полностью"} ${fact.title ?? fact.key}`}
        onClick={onToggle}>
        <span ref={nameRef} className={`facts-cell-content ${fact.title ? "" : "font-mono"}`}>{fact.title ?? fact.key}</span>
        <svg className="facts-toggle-chevron" aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none">
          <path d="m3.5 5.5 3.5 3.5 3.5-3.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button> : <span ref={nameRef} className={`facts-cell-content ${fact.title ? "" : "font-mono"}`}>{fact.title ?? fact.key}</span>}
    </td>
    <td><div ref={valueRef} className="facts-cell-content"><FactValue value={fact.value} /></div></td>
    <td><div ref={sourceRef} className="facts-cell-content">
      {fact.url ? <a className="link" href={fact.url} target="_blank" rel="noreferrer">{fact.source} ↗</a> : fact.source}
    </div></td>
  </tr>;
}

export function FactsTable({ facts }: { facts: Fact[] }) {
  const [expanded, setExpanded] = useState<number | null>(null);

  return (
    <div className="card overflow-x-auto">
      <table className="tbl facts-table">
        <colgroup><col className="facts-col-name" /><col className="facts-col-value" /><col className="facts-col-source" /></colgroup>
        <thead><tr><th>Факт</th><th>Значение</th><th>Источник</th></tr></thead>
        <tbody>
          {facts.map((fact, index) => <FactRow key={`${fact.key}-${index}`} fact={fact}
            expanded={expanded === index} onToggle={() => setExpanded(expanded === index ? null : index)} />)}
        </tbody>
      </table>
    </div>
  );
}
