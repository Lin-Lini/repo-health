"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { API_BASE } from "@/lib/api";

export function AnalyzeButton({ org, slug, isPrivate = false }: { org: string; slug: string; isPrivate?: boolean }) {
  const router = useRouter();
  const [state, setState] = useState<"idle" | "busy" | "queued" | "error">("idle");
  const [message, setMessage] = useState("");
  const refreshTimer = useRef<number | null>(null);

  useEffect(() => () => {
    if (refreshTimer.current !== null) window.clearTimeout(refreshTimer.current);
  }, []);

  async function run() {
    setState("busy");
    try {
      const path = isPrivate ? `/api/v1/me/repos/${org}/${slug}/analyze` : `/api/v1/repos/${org}/${slug}/analyze`;
      const res = await fetch(`${API_BASE}${path}`, { method: "POST", credentials: "include" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setState("error");
        setMessage(body.detail ?? `HTTP ${res.status}`);
        return;
      }
      setState("queued");
      setMessage(body.status === "already_running" ? "анализ уже выполняется" : "анализ запланирован");
      if (refreshTimer.current !== null) window.clearTimeout(refreshTimer.current);
      refreshTimer.current = window.setTimeout(() => router.refresh(), 7000);
    } catch (e) {
      setState("error");
      setMessage(e instanceof Error ? e.message : "ошибка");
    }
  }

  return (
    <div className="text-right">
      <button type="button" onClick={run} disabled={state === "busy"} className="btn btn-primary">
        {state === "busy" ? "Запуск…" : "Пересчитать"}
      </button>
      {message && <div className={`text-[11.5px] mt-1.5 max-w-[180px] ${state === "error" ? "text-bad" : "text-muted"}`}>{message}</div>}
    </div>
  );
}
