"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { API_BASE } from "@/lib/api";

export function AnalyzeButton({ org, slug }: { org: string; slug: string }) {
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
      const res = await fetch(`${API_BASE}/api/v1/repos/${org}/${slug}/analyze`, { method: "POST" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setState("error");
        setMessage(body.detail ?? `HTTP ${res.status}`);
        return;
      }
      setState("queued");
      setMessage(body.status === "already_running" ? "анализ уже выполняется" : "в очереди, обновим через несколько секунд");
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
        {state === "busy" ? "Запускаем…" : "Пересчитать"}
      </button>
      {message && <div className={`text-[11.5px] mt-1.5 max-w-[180px] ${state === "error" ? "text-bad" : "text-muted"}`}>{message}</div>}
    </div>
  );
}
