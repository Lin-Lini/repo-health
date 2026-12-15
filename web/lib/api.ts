export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";
/** Адрес API для запросов с сервера: внутри контейнера ходим напрямую, минуя публичный домен. */
const SSR_BASE = process.env.API_INTERNAL_BASE || process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

export type Categories = Record<string, { score: number | null; status: string; coverage: number; title: string; weight: number }>;

export interface RepoSummary {
  rank: number | null;
  id: string;
  org: string;
  slug: string;
  full_name: string;
  web_url: string;
  language: string | null;
  description: string;
  total: number | null;
  confidence: number | null;
  categories: Categories | null;
  likes: number;
  reactions: Record<string, number>;
  rating_percentile: number | null;
  last_updated: string | null;
  last_analyzed_at: string | null;
  analysis_kind: string | null;
  has_signals: boolean;
  rank_delta_30d: number | null;
  score_delta_30d: number | null;
}

export interface Portfolio {
  org: string;
  repositories: number;
  scored: number;
  average_score: number | null;
  score_coverage_pct: number;
  methodology_versions: string[];
  categories: Record<string, { average: number; scored: number }>;
  history: { day: string; total: number; scored: number }[];
  alerts: PortfolioRepo[];
  repos: PortfolioRepo[];
}

export interface PortfolioRepo {
  org: string;
  slug: string;
  full_name: string;
  total: number | null;
  confidence: number | null;
  last_analyzed_at: string | null;
  decline: { before: number; after: number; delta: number; from: string; to: string;
    category_changes: { id: string; delta: number | null }[];
    metric_changes: { id: string; title: string; before: string; after: string }[] } | null;
}

export type CommonComparisonBasis =
  | { status: "ok"; methodology_version: string; categories: string[]; weight_pct: number;
      different_coverage: boolean; scores: Record<string, number> }
  | { status: "unavailable"; reason: string };

export interface Metric {
  id: string;
  title: string;
  unit: string;
  display: string;
  weight: number;
  raw: unknown;
  raw_text: string;
  norm: number | null;
  norm_pct: number | null;
  contribution: number | null;
  evidence: string[];
  has_data: boolean;
  state?: string;
  reason?: string;
}

export interface Category {
  lower?: number | null;
  upper?: number | null;
  id: string;
  title: string;
  weight: number;
  status: string;
  score: number | null;
  raw_score: number | null;
  coverage: number | null;
  reason: string;
  gates: { id: string; title: string; cap: number; applied: boolean }[];
  modifiers: { id: string; title: string; factor: number }[];
  metrics: Metric[];
}

export interface Recommendation {
  id: string | null;
  rule_id: string;
  category: string;
  priority: number;
  severity: string;
  severity_title: string;
  effort: string;
  effort_title: string;
  title: string;
  problem: string;
  why: string;
  action: string;
  evidence: { key: string; url: string }[];
  expected_delta: number | null;
  delta_note: string;
}

export interface Fact {
  key: string;
  title?: string;
  value: unknown;
  source: string;
  url: string;
  observed_at: string | null;
}

export interface HistoryImpact {
  from: string;
  to: string;
  before: number;
  after: number;
  delta: number;
  category_deltas: { id: string; before: number; after: number; delta: number }[];
}

export interface AnalysisChange {
  cause: "evidence" | "time";
  from: string;
  to: string;
  before: number | null;
  after: number | null;
  delta: number | null;
  comparable: boolean;
  coverage_before: number;
  coverage_after: number;
  category_changes: { id: string; before: number | null; after: number | null; delta: number | null; kind: "changed" | "new_data" | "lost_data" }[];
  metric_changes: { id: string; category: string; title: string; before: string; after: string }[];
  recommendation_changes: { rule_id: string; title: string; status: "still_open" | "new" | "no_longer_triggered" | "unverifiable" }[];
}

export interface ScreeningSummary {
  total: number;
  scored: number;
  unanalyzed: number;
  needs_screening: number;
  coverage_pct: number;
  min_confidence: number;
  by_tier: { tier: string; total: number; scored: number; needs_screening: number; coverage_pct: number }[];
  by_language: { language: string; total: number; scored: number; coverage_pct: number }[];
}

export interface RepoView {
  repository: RepoSummary & { default_branch: string; is_empty: boolean; tier: string; visibility: string; analysis_scope: "public" | "personal" };
  score: {
    id: string | null;
    total: number | null;
    confidence: number;
    coverage_pct: number;
    methodology_version: string;
    computed_at: string | null;
    verdict: string;
    assessment?: {lower: number | null; upper: number | null; eligible: boolean; reasons: string[]; risks: {id: string; title: string; cap: number}[]} | null;
    flags: { id: string; title: string }[];
    formula: string;
    strengths: { id: string; title: string; raw: unknown; unit: string; display: string; text: string; norm: number }[];
    weaknesses: { id: string; title: string; raw: unknown; unit: string; display: string; text: string; norm: number }[];
    no_data: { id: string; category: string; title: string; reason: string }[];
  } | null;
  categories: Category[];
  recommendations: Recommendation[];
  snapshot: {
    id: string | null;
    collected_at: string;
    content_hash: string;
    size_class: string;
    coverage: Record<string, { status: string; completeness: number; note: string; error: string; seconds: number }>;
    facts: Fact[];
    sections: Record<string, unknown>;
  } | null;
  last_run: {
    id: string;
    status: string;
    trigger: string;
    kind: string;
    started_at: string | null;
    finished_at: string | null;
    source_statuses: Record<string, string>;
    unchanged: boolean;
    error: string | null;
  } | null;
  history: { day: string; total: number | null; rank: number | null; categories: Record<string, number | null>; methodology_version?: string }[];
  impact: HistoryImpact | null;
  change: AnalysisChange | null;
}

async function get<T>(path: string, revalidate = 0, sessionCookie?: string): Promise<T> {
  const base = typeof window === "undefined" ? SSR_BASE : API_BASE;
  const headers = sessionCookie ? { Cookie: `repohealth_session=${sessionCookie}` } : undefined;
  const res = await fetch(`${base}${path}`, revalidate ? { next: { revalidate }, headers } : { cache: "no-store", headers });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

export const api = {
  portfolio: (org: string) => get<Portfolio>(`/api/v1/portfolios/${encodeURIComponent(org)}`),
  leaderboard: (query: string) => get<RepoSummary[]>(`/api/v1/leaderboard${query}`),
  leaderboardCount: (query: string) => get<{ total: number }>(`/api/v1/leaderboard/count${query}`),
  languages: () => get<{ language: string; count: number }[]>("/api/v1/languages", 60),
  stats: () =>
    get<{
      repositories: number;
      scored: number;
      unscored: number;
      can_request_repository: boolean;
      score_coverage_pct: number;
      average_score: number | null;
      by_tier: Record<string, number>;
      runs_24h: Record<string, number>;
      screening: ScreeningSummary;
      sync: {
        source: string;
        catalog_synced_at: string | null;
        last_analysis_at: string | null;
        discovery_hours: number;
        screening_minutes: number;
        catalog_cycle_processed: number;
        catalog_resume_pending: boolean;
        latest_discovery: {
          status: "running" | "stalled" | "completed" | "partial" | "failed";
          started_at: string;
          updated_at: string;
          seen: number;
          new: number;
          changed: number;
          org_added: number;
          deactivated: number;
          failed_orgs: string[];
          stop_reason: string | null;
        } | null;
      };
    }>("/api/v1/stats"),
  repo: (org: string, slug: string, sessionCookie?: string) => get<RepoView>(`/api/v1/repos/${org}/${slug}`, 0, sessionCookie),
  history: (org: string, slug: string, days = 90) =>
    get<{ points: { day: string; total: number | null; rank: number | null }[]; movement: Record<string, { days: number; score_delta: number | null; rank_delta: number | null }> }>(
      `/api/v1/repos/${org}/${slug}/history?days=${days}`,
    ),
  compare: (repos: string[]) => get<{ repositories: RepoSummary[]; categories: string[]; common_basis: CommonComparisonBasis }>(
    `/api/v1/compare?${new URLSearchParams({ repos: repos.join(",") }).toString()}`),
  methodology: () => get<{ methodology: Record<string, unknown>; rules: Record<string, unknown>[] }>("/api/v1/methodology", 300),
};

export const CATEGORY_ORDER = ["security", "code_health", "activity", "docs", "ci", "issues"];
/** Компактные подписи для узких колонок рейтинга */
export const CATEGORY_ABBR: Record<string, string> = {
  security: "Безоп.",
  code_health: "Код",
  activity: "Актив.",
  docs: "Докум.",
  ci: "CI/CD",
  issues: "Задачи",
};

export const CATEGORY_SHORT: Record<string, string> = {
  security: "Безопасность",
  code_health: "Код",
  activity: "Активность",
  docs: "Документация",
  ci: "CI/CD",
  issues: "Задачи",
};

export function scoreColor(v: number | null | undefined): string {
  if (v === null || v === undefined) return "var(--none)";
  return v >= 70 ? "var(--good)" : v >= 40 ? "var(--warn)" : "var(--bad)";
}

export function formatDate(value: string | null | undefined, withTime = false): string {
  // Форматируем в UTC: иначе сервер и браузер в разных часовых поясах дадут разный текст
  // и React сообщит о рассинхроне при гидратации.
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  const date = d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" });
  if (!withTime) return date;
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${date}, ${time} UTC`;
}

export function relativeDays(value: string | null | undefined): string {
  if (!value) return "—";
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86400000);
  if (Number.isNaN(days)) return "—";
  if (days <= 0) return "сегодня";
  if (days === 1) return "вчера";
  if (days < 30) return `${days} дн. назад`;
  if (days < 365) return `${Math.round(days / 30)} мес. назад`;
  return `${(days / 365).toFixed(1)} года назад`;
}
