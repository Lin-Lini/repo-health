"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { API_BASE } from "@/lib/api";

type Result = { status: "queued" | "indexed" | "already_indexed"; org: string; slug: string };

export function RequestPublicRepo({ initialRef }: { initialRef: string }) {
  const [value, setValue] = useState(initialRef);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError("");
    setResult(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/catalog/request`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repository: value }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Не удалось добавить репозиторий");
      setResult(body as Result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось добавить репозиторий");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mt-5 mx-auto max-w-xl text-left rounded-xl border border-line bg-surface p-4">
      <div className="font-medium text-[13px]">Репозиторий есть в SourceCraft?</div>
      <p className="text-muted text-[12px] mt-1">Добавьте публичный проект, который ещё не попал в каталог. Дальше сервис будет обновлять его автоматически.</p>
      <form onSubmit={submit} className="flex flex-col sm:flex-row gap-2 mt-3">
        <input className="px-3 py-2 rounded-lg border border-line bg-surface text-[13px] flex-1 min-w-0 focus-ring"
          aria-label="Публичный репозиторий SourceCraft" value={value} onChange={(event) => setValue(event.target.value)}
          placeholder="org/slug или ссылка" required maxLength={700} />
        <button className="btn btn-primary" type="submit" disabled={pending}>{pending ? "Проверяем…" : "Добавить"}</button>
      </form>
      {error && <p role="alert" className="text-bad text-[12px] mt-2">{error}</p>}
      {result && <p role="status" className="text-[12px] mt-2">
        {result.status === "queued" ? "Проект добавлен, анализ поставлен в очередь. " :
          result.status === "already_indexed" ? "Проект уже есть в каталоге. " : "Проект добавлен, анализ запустится автоматически. "}
        <Link className="text-accent underline" href={`/repo/${encodeURIComponent(result.org)}/${encodeURIComponent(result.slug)}`}>Открыть карточку</Link>
      </p>}
    </div>
  );
}
