"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";

export function BadgeSnippet({ org, slug }: { org: string; slug: string }) {
  const [copied, setCopied] = useState(false);
  const [origin, setOrigin] = useState(API_BASE);
  useEffect(() => {
    const id = window.setTimeout(() => setOrigin(window.location.origin), 0);
    return () => window.clearTimeout(id);
  }, []);
  const badgeUrl = `${API_BASE}/badge/${org}/${slug}.svg`;
  const markdown = `[![Repo Health](${badgeUrl})](${origin}/repo/${org}/${slug})`;
  return (
    <div className="card p-4 space-y-2.5">
      <div className="flex items-center gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={badgeUrl} alt="Repo Health badge" height={20} />
        <span className="text-[12.5px] text-muted">Бейдж для README</span>
      </div>
      <div className="flex gap-2">
        <code className="flex-1 text-[11.5px] bg-bg border border-line rounded px-2 py-1.5 overflow-x-auto whitespace-nowrap font-mono">
          {markdown}
        </code>
        <button
          type="button"
          onClick={() => {
            navigator.clipboard.writeText(markdown);
            setCopied(true);
            setTimeout(() => setCopied(false), 1800);
          }}
          className="px-2.5 py-1.5 rounded-md border border-line text-[12.5px] hover:border-accent hover:text-accent transition-colors shrink-0"
        >
          {copied ? "скопировано" : "копировать"}
        </button>
      </div>
    </div>
  );
}
