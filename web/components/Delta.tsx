export function Delta({ value, suffix = "", invert = false }: { value: number | null; suffix?: string; invert?: boolean }) {
  if (value === null || value === 0) return <span className="text-muted">—</span>;
  const positive = invert ? value < 0 : value > 0;
  return (
    <span className={positive ? "text-good" : "text-bad"}>
      {value > 0 ? "▲" : "▼"} {Math.abs(value)}
      {suffix}
    </span>
  );
}
