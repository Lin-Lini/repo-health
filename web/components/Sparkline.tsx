export function Sparkline({
  points,
  width = 240,
  height = 46,
}: {
  points: { day: string; total: number | null }[];
  width?: number;
  height?: number;
}) {
  const values = points.filter((p) => p.total !== null) as { day: string; total: number }[];
  if (values.length < 2) return <div className="text-[12px] text-muted">Недостаточно точек для графика: нужен минимум второй анализ.</div>;
  const min = Math.min(...values.map((v) => v.total));
  const max = Math.max(...values.map((v) => v.total));
  const span = Math.max(max - min, 5);
  const pad = 3;
  const x = (i: number) => pad + (i * (width - pad * 2)) / (values.length - 1);
  const y = (v: number) => height - pad - ((v - min) / span) * (height - pad * 2);
  const d = values.map((v, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(v.total).toFixed(1)}`).join(" ");
  const area = `${d} L${x(values.length - 1).toFixed(1)},${height} L${pad},${height} Z`;
  return (
    <svg width={width} height={height} className="overflow-visible">
      <path d={area} fill="var(--accent)" opacity="0.08" />
      <path d={d} fill="none" stroke="var(--accent)" strokeWidth="1.8" strokeLinejoin="round" />
      {values.map((v, i) => (
        <circle key={v.day} cx={x(i)} cy={y(v.total)} r={i === values.length - 1 ? 3 : 1.8} fill="var(--accent)">
          <title>{`${v.day}: ${v.total}`}</title>
        </circle>
      ))}
    </svg>
  );
}
