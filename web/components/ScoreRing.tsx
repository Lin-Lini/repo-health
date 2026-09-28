import { scoreColor } from "@/lib/api";

export function ScoreRing({
  value,
  size = 132,
  stroke = 10,
  caption = "из 100",
}: {
  value: number | null;
  size?: number;
  stroke?: number;
  caption?: string;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const filled = value === null ? 0 : (Math.max(0, Math.min(100, value)) / 100) * c;
  const color = scoreColor(value);
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--line)" strokeWidth={stroke} />
        {value !== null && (
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke={color}
            strokeWidth={stroke}
            strokeDasharray={`${filled} ${c - filled}`}
            strokeLinecap="round"
          />
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <div className="font-bold leading-none tabular-nums tracking-tight" style={{ color, fontSize: size * 0.31 }}>
          {value === null ? "—" : Math.round(value * 10) / 10}
        </div>
        <div className="text-muted mt-1.5" style={{ fontSize: size * 0.095 }}>
          {caption}
        </div>
      </div>
    </div>
  );
}

export function ScoreBar({ value, status }: { value: number | null; status: string }) {
  const known = status === "ok" && value !== null;
  const width = known ? Math.max(0, Math.min(100, value)) : 0;
  return (
    <div className="h-1.5 rounded-full bg-line overflow-hidden">
      {known && <div className="h-full rounded-full transition-all" style={{ width: `${width}%`, background: scoreColor(value) }} />}
    </div>
  );
}

export function NoDataIcon({ className = "" }: { className?: string }) {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden className={className}>
      <circle cx="8" cy="8" r="6.6" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.6 2.6" />
    </svg>
  );
}
