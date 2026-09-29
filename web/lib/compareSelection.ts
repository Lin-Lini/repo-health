"use client";

import { useSyncExternalStore } from "react";

const KEY = "repo-health-compare-selection";
const EVENT = "repo-health-compare-selection-change";
const EMPTY = "[]";

function snapshot(): string {
  return typeof window === "undefined" ? EMPTY : sessionStorage.getItem(KEY) ?? EMPTY;
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

function parse(raw: string): string[] {
  try {
    const value: unknown = JSON.parse(raw);
    return Array.isArray(value) ? [...new Set(value.filter((item): item is string => typeof item === "string"))].slice(0, 5) : [];
  } catch {
    return [];
  }
}

function write(names: string[]) {
  sessionStorage.setItem(KEY, JSON.stringify(names));
  window.dispatchEvent(new Event(EVENT));
}

export function setCompareSelection(names: string[]) {
  write(parse(JSON.stringify(names)));
}

export function useCompareSelection() {
  const names = parse(useSyncExternalStore(subscribe, snapshot, () => EMPTY));
  return {
    names,
    toggle(name: string) {
      const current = parse(snapshot());
      if (current.includes(name)) write(current.filter((item) => item !== name));
      else if (current.length < 5) write([...current, name]);
    },
    remove(name: string) {
      write(parse(snapshot()).filter((item) => item !== name));
    },
    clear() {
      write([]);
    },
  };
}
