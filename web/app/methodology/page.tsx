import { API_BASE, CATEGORY_SHORT } from "@/lib/api";

const SSR_BASE = process.env.API_INTERNAL_BASE || API_BASE;

export const dynamic = "force-dynamic";

interface MethodologyDoc {
  version: string;
  min_category_coverage: number;
  categories: Record<string, { weight: number; title: string; short: string }>;
  metrics: { id: string; category: string; weight: number; title: string; unit?: string; normalize: Record<string, unknown> }[];
  gates: { id: string; category: string; cap: number; title: string }[];
  modifiers: { id: string; category: string; title: string }[];
}

function normText(spec: Record<string, unknown>): string {
  const fn = spec.fn as string;
  if (fn === "linear") return `линейно: ${spec.lo} → 0, ${spec.hi} → 1`;
  if (fn === "log_saturate") return `1 − exp(−x/${spec.k}) — убывающая отдача`;
  if (fn === "recency") return `exp(−дни/${spec.tau}) — свежесть`;
  if (fn === "ratio") return "доля 0..1";
  if (fn === "bool") return "да → 1, нет → 0";
  if (fn === "steps") return `ступени: ${(spec.steps as [number, number][]).map(([t, v]) => `≥${t} → ${v}`).join(", ")}`;
  return fn;
}

export default async function MethodologyPage() {
  const res = await fetch(`${SSR_BASE}/api/v1/methodology`, { cache: "no-store" }).catch(() => null);
  if (!res || !res.ok) {
    return <p className="text-muted">Методика недоступна: сервис API не отвечает.</p>;
  }
  const { methodology: m } = (await res.json()) as { methodology: MethodologyDoc };

  return (
    <div className="space-y-6 max-w-[980px]">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">Методика Repo Health Score</h1>
        <p className="text-muted mt-1">
          Версия {m.version}. Активная конфигурация весов, метрик и ограничений.
        </p>
      </div>

      <section className="card p-5">
        <h2 className="text-[16px] font-semibold mb-2">Формула</h2>
        <pre className="text-[12.5px] bg-surface-2 border border-line rounded-lg p-4 overflow-x-auto font-mono leading-relaxed">{`metric_i ∈ [0,1] — нормализованное значение метрики или «нет данных»
S_c      = Σ w_i·metric_i / Σ w_i        по доступным метрикам категории c
cov_c    = Σ w_i (доступных) / Σ w_i (всех); категория участвует при cov_c ≥ ${m.min_category_coverage}
         Исключение: доказанное отсутствие SourceCraft CI даёт категории 0
S_c      = min(S_c, cap)                 если сработало ограничение (gate)
Score    = 100 · Σ W_c·S_c / Σ W_c       по категориям со статусом ≠ «нет данных»
confidence = Σ W_c (доступных) / Σ W_c (всех)`}</pre>
        <ul className="mt-3 space-y-1 text-[13px] text-ink/90 list-disc pl-5">
          <li>Отсутствие данных исключает метрику из расчёта: её вес перераспределяется внутри категории.</li>
          <li>Установленный факт отсутствия (нет лицензии, нет CI, нет тестов) — это ноль, а не «нет данных».</li>
          <li>Если полное дерево подтверждает отсутствие .sourcecraft/ci.yaml, категория CI получает 0 даже без доступа к истории запусков. Недоступные метрики запусков остаются помечены как «нет данных».</li>
          <li>Комментарии AppSec в PR не показывают статус и критичность уязвимостей, поэтому не участвуют в оценке безопасности.</li>
          <li>Ожидаемый эффект рекомендации показывается только если после симуляции набор оценённых категорий остаётся тем же.</li>
          <li>Оценки сообщества не входят в Score: популярность не может подменить здоровье проекта.</li>
          <li>Пустой репозиторий не оценивается вовсе.</li>
        </ul>
      </section>

      <section className="card overflow-hidden">
        <div className="px-4 py-3 bg-surface-2 border-b border-line font-medium">Категории и веса</div>
        <table className="tbl">
          <tbody>
            {Object.entries(m.categories).map(([id, c]) => (
              <tr key={id}>
                <td className="w-[280px]">{c.title}</td>
                <td className="num !text-left font-medium">{c.weight}%</td>
                <td className="text-muted">{m.metrics.filter((x) => x.category === id).length} метрик</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {Object.entries(m.categories).map(([id, c]) => (
        <section key={id} className="card overflow-hidden">
          <div className="px-4 py-3 bg-surface-2 border-b border-line">
            <span className="font-medium">{c.title}</span> <span className="text-muted text-[12.5px]">вес {c.weight}%</span>
          </div>
          <table className="tbl">
            <thead>
              <tr>
                <th>Метрика</th>
                <th>Единица</th>
                <th className="num">Вес</th>
                <th>Нормализация</th>
              </tr>
            </thead>
            <tbody>
              {m.metrics
                .filter((x) => x.category === id)
                .map((x) => (
                  <tr key={x.id}>
                    <td>
                      {x.title}
                      <div className="text-[11.5px] text-muted font-mono">{x.id}</div>
                    </td>
                    <td className="text-muted">{x.unit || "—"}</td>
                    <td className="num">{x.weight}</td>
                    <td className="text-muted">{normText(x.normalize)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </section>
      ))}

      <section className="card overflow-hidden">
        <div className="px-4 py-3 bg-surface-2 border-b border-line font-medium">
          Ограничения: существенная проблема не даёт категории высокую оценку
        </div>
        <table className="tbl">
          <tbody>
            {m.gates.map((g) => (
              <tr key={g.id}>
                <td>{g.title}</td>
                <td className="text-muted w-[190px]">{CATEGORY_SHORT[g.category] ?? g.category}</td>
                <td className="num !text-left w-[130px]">не выше {g.cap}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card p-5">
        <h2 className="text-[16px] font-semibold mb-2">Защита от накрутки</h2>
        <ul className="space-y-1 text-[13px] text-ink/90 list-disc pl-5">
          <li>Пустые коммиты, merge-коммиты и залпы (более 20 коммитов автора за 10 минут) не считаются осмысленной работой.</li>
          <li>Коммиты ботов исключаются из числа авторов и из bus factor.</li>
          <li>Счётчики нормализуются логарифмически: тысяча коммитов не даёт преимущества перед сотней.</li>
          {m.modifiers.map((mod) => (
            <li key={mod.id}>{mod.title} — оценка активности умножается на индекс подлинности.</li>
          ))}
          <li>Оценки сообщества не влияют на Score, повторный анализ ограничен по частоте.</li>
        </ul>
      </section>

      <p className="text-muted text-[12.5px]">
        Полное описание в машиночитаемом виде:{" "}
        <a className="link" href={`${API_BASE}/api/v1/methodology`}>
          JSON
        </a>{" "}
        ·{" "}
        <a className="link" href={`${API_BASE}/api/v1/methodology.md`}>
          Markdown
        </a>
      </p>
    </div>
  );
}
