"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { API_BASE, formatDate, relativeDays, scoreColor } from "@/lib/api";

interface Me {
  authenticated: boolean;
  oauth_configured: boolean;
  user?: { id: string; login: string; display_name: string; avatar_url: string; sourcecraft_username: string | null };
  token_connected?: boolean;
  token_last_used?: string | null;
}

interface AuthConfig {
  oauth_configured: boolean;
  sourcecraft_configured: boolean;
  source: "server" | "service" | "missing";
  redirect_uri: string;
}

interface MyRepo {
  id: string;
  org: string;
  slug: string;
  full_name: string;
  visibility: string;
  description: string;
  language: string | null;
  is_empty: boolean;
  last_updated: string | null;
  total: number | null;
  last_analyzed_at: string | null;
}

const VISIBILITY: Record<string, string> = { public: "публичный", internal: "внутренний", private: "приватный" };
const VISIBILITY_FILTERS = ["all", "public", "internal", "private"] as const;

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "include", ...init });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((body as { detail?: string }).detail ?? `HTTP ${res.status}`);
  return body as T;
}

function requestError(e: unknown): string {
  const message = e instanceof Error ? e.message : "ошибка";
  return message === "Failed to fetch" ? "API недоступен" : message;
}

function oauthErrorText(code: string | null): string | null {
  if (!code) return null;
  const map: Record<string, string> = {
    bad_state: "Не удалось подтвердить OAuth-сессию. Попробуйте войти ещё раз.",
    token_exchange: "Яндекс ID не выдал access token. Проверьте настройки OAuth-приложения.",
    userinfo: "Не удалось получить профиль Яндекс ID.",
  };
  return map[code] ?? `Яндекс ID вернул ошибку: ${code}`;
}

function StatusPill({ tone, children }: { tone: "ok" | "warn" | "muted"; children: React.ReactNode }) {
  const cls = {
    ok: "bg-good-soft text-good border-good/20",
    warn: "bg-warn-soft text-warn border-warn/20",
    muted: "bg-surface-3 text-muted border-line",
  }[tone];
  return <span className={`pill ${cls}`}>{children}</span>;
}

function HelpButton({ onClick, label = "Пояснение" }: { onClick: () => void; label?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="size-8 rounded-full border border-line bg-surface text-[14px] font-semibold text-muted hover:text-ink hover:border-accent focus-ring"
    >
      ?
    </button>
  );
}

function HelpModal({ config, onClose }: { config: AuthConfig | null; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4 py-6">
      <button type="button" aria-label="Закрыть" className="absolute inset-0 bg-ink/38" onClick={onClose} />
      <section role="dialog" aria-modal="true" aria-labelledby="cabinet-help-title" className="card relative w-full max-w-[720px] overflow-hidden shadow-xl">
        <div className="px-5 py-4 border-b border-line bg-surface-2 flex items-start justify-between gap-3">
          <div>
            <div className="text-[12px] text-accent font-medium">Настройка доступа</div>
            <h2 id="cabinet-help-title" className="text-[18px] font-semibold mt-0.5">Что взять и куда вставить</h2>
          </div>
          <button type="button" onClick={onClose} className="btn !py-1.5" aria-label="Закрыть подсказку">
            Закрыть
          </button>
        </div>
        <div className="p-5 space-y-4 text-[13px]">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="rounded-lg border border-line p-3">
              <div className="font-medium">1. Яндекс ID</div>
              <p className="text-muted mt-1">На oauth.yandex.ru создайте OAuth-приложение типа Web service и добавьте адрес возврата ниже.</p>
            </div>
            <div className="rounded-lg border border-line p-3">
              <div className="font-medium">2. OAuth-ключи</div>
              <p className="text-muted mt-1">Client ID и Client secret вставляются в первичную настройку сервиса, если вход ещё не включён.</p>
            </div>
            <div className="rounded-lg border border-line p-3">
              <div className="font-medium">3. SourceCraft PAT</div>
              <p className="text-muted mt-1">После входа создайте Personal Access Token в SourceCraft с правом Repository Viewer и подключите его здесь.</p>
            </div>
          </div>
          <div className="rounded-lg border border-line bg-surface-2 p-3">
            <div className="text-muted text-[12px] mb-1">Redirect URI для приложения Яндекс ID</div>
            <code className="block rounded-md border border-line bg-surface px-3 py-2 text-[12px] font-mono break-all">
              {config?.redirect_uri ?? `${API_BASE}/auth/yandex/callback`}
            </code>
          </div>
          <div className="text-muted space-y-1.5">
            <p>Яндекс ID отвечает только за вход пользователя. Доступ к репозиториям SourceCraft сервис получает через персональный токен пользователя.</p>
            <p>Служебные и пользовательские токены хранятся зашифрованно. Технические ключи экземпляра сервис создаёт сам в постоянном хранилище.</p>
          </div>
        </div>
      </section>
    </div>
  );
}

function FlowSteps({ me, repos }: { me: Me; repos: MyRepo[] | null }) {
  const steps = [
    {
      title: "Яндекс ID",
      state: me.authenticated ? "личность подтверждена" : "ожидает входа",
      done: me.authenticated,
      active: !me.authenticated,
    },
    {
      title: "SourceCraft",
      state: me.token_connected ? "доступ проверен" : "нужен read-only токен",
      done: Boolean(me.token_connected),
      active: me.authenticated && !me.token_connected,
    },
    {
      title: "Анализ",
      state: repos ? `${repos.length} репозиториев` : "список появится здесь",
      done: Boolean(repos),
      active: Boolean(me.authenticated && me.token_connected),
    },
  ];

  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
      {steps.map((step, i) => (
        <div key={step.title} className="step-tile" data-active={step.active} data-done={step.done}>
          <div className="flex items-center gap-2">
            <span className="step-index">{i + 1}</span>
            <span className="font-medium text-[13px]">{step.title}</span>
          </div>
          <div className="text-muted text-[12.5px] mt-2">{step.state}</div>
        </div>
      ))}
    </div>
  );
}

function LoginCard({
  configured,
  config,
  busy,
  onConfigure,
  onHelp,
}: {
  configured: boolean;
  config: AuthConfig | null;
  busy: string | null;
  onConfigure: (clientId: string, clientSecret: string, sourcecraftPat: string) => Promise<void>;
  onHelp: () => void;
}) {
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [servicePat, setServicePat] = useState("");
  const oauthReady = configured || (clientId.trim().length >= 8 && clientSecret.trim().length >= 8);
  const sourcecraftReady = Boolean(config?.sourcecraft_configured) || servicePat.trim().length >= 10;
  const canSubmit = (!configured || !config?.sourcecraft_configured) && oauthReady && sourcecraftReady;
  const setupComplete = configured && Boolean(config?.sourcecraft_configured);

  return (
    <section className="card overflow-hidden">
      <div className="grid grid-cols-1 lg:grid-cols-[1.05fr_0.95fr]">
        <div className="p-6 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-[12px] text-accent font-medium">Шаг 1</div>
              <h2 className="text-[20px] font-semibold tracking-tight mt-1">Войти через Яндекс ID</h2>
            </div>
            <HelpButton onClick={onHelp} />
          </div>
          <div className="max-w-[620px]">
            <p className="text-muted mt-2 max-w-[620px]">
              Кабинет привязывает результаты анализа к пользователю SourceCraft и скрывает приватные репозитории от остальных.
            </p>
          </div>
          {configured ? (
            <a href={`${API_BASE}/auth/yandex/login`} className="btn btn-primary">
              Продолжить через Яндекс ID
            </a>
          ) : (
            <div className="rounded-lg border border-warn/25 bg-warn-soft px-3.5 py-3 text-[13px] text-warn">
              Сервер ещё не настроен. Заполните форму справа один раз после деплоя.
            </div>
          )}
        </div>
        <div className="border-t lg:border-l lg:border-t-0 border-line bg-surface-2 p-5 space-y-3">
          {setupComplete ? (
            <>
              <div className="flex items-center justify-between gap-3">
                <div className="text-[13px] font-medium">Сервис настроен</div>
                <StatusPill tone="ok">{config?.source === "server" ? "сервер" : "сервис"}</StatusPill>
              </div>
              <div className="text-muted text-[12.5px]">После входа подключите SourceCraft PAT, чтобы увидеть доступные репозитории.</div>
            </>
          ) : (
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                void onConfigure(clientId, clientSecret, servicePat);
              }}
            >
              <div>
                <div className="text-[13px] font-medium">Первичная настройка сервиса</div>
                <div className="text-muted text-[12px] mt-1">Данные сохраняются на сервере и переживают перезапуск контейнера.</div>
              </div>
              {!config?.sourcecraft_configured && (
                <label className="block text-[12px] text-muted">
                  Служебный SourceCraft PAT
                  <input
                    type="password"
                    value={servicePat}
                    onChange={(e) => setServicePat(e.target.value)}
                    autoComplete="off"
                    placeholder="PAT для обхода публичного каталога"
                    className="mt-1 w-full px-3 py-2 rounded-md border border-line bg-surface text-[13px] font-mono focus-ring"
                  />
                </label>
              )}
              {!configured && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  <label className="block text-[12px] text-muted">
                    Client ID
                    <input
                      value={clientId}
                      onChange={(e) => setClientId(e.target.value)}
                      autoComplete="off"
                      className="mt-1 w-full px-3 py-2 rounded-md border border-line bg-surface text-[13px] font-mono focus-ring"
                    />
                  </label>
                  <label className="block text-[12px] text-muted">
                    Client secret
                    <input
                      type="password"
                      value={clientSecret}
                      onChange={(e) => setClientSecret(e.target.value)}
                      autoComplete="off"
                      className="mt-1 w-full px-3 py-2 rounded-md border border-line bg-surface text-[13px] font-mono focus-ring"
                    />
                  </label>
                </div>
              )}
              <button type="submit" disabled={busy === "oauth" || !canSubmit} className="btn btn-primary">
                {busy === "oauth" ? "Сохраняем..." : "Сохранить настройки"}
              </button>
            </form>
          )}
        </div>
      </div>
    </section>
  );
}

function ProfileCard({ me, onLogout }: { me: Me; onLogout: () => Promise<void> }) {
  return (
    <section className="card p-4 flex items-center gap-3">
      {me.user?.avatar_url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={me.user.avatar_url} alt="" className="size-10 rounded-full border border-line" />
      ) : (
        <div className="size-10 rounded-full bg-surface-3 border border-line" />
      )}
      <div className="min-w-0">
        <div className="font-medium truncate">{me.user?.display_name || me.user?.login}</div>
        <div className="text-muted text-[12.5px] truncate">
          Яндекс ID: {me.user?.login}
          {me.user?.sourcecraft_username && ` · SourceCraft: ${me.user.sourcecraft_username}`}
        </div>
      </div>
      <button type="button" onClick={() => void onLogout()} className="ml-auto btn !py-1.5">
        Выйти
      </button>
    </section>
  );
}

function TokenCard({
  me,
  token,
  setToken,
  showToken,
  setShowToken,
  busy,
  connect,
  disconnect,
  onHelp,
}: {
  me: Me;
  token: string;
  setToken: (v: string) => void;
  showToken: boolean;
  setShowToken: (v: boolean) => void;
  busy: string | null;
  connect: () => Promise<void>;
  disconnect: () => Promise<void>;
  onHelp: () => void;
}) {
  return (
    <section className="card overflow-hidden">
      <div className="px-5 py-4 border-b border-line bg-surface-2 flex items-start justify-between gap-3">
        <div>
          <div className="text-[12px] text-accent font-medium">Шаг 2</div>
          <h2 className="text-[16px] font-semibold mt-0.5">Доступ к репозиториям SourceCraft</h2>
          <p className="text-muted text-[12.5px] mt-1">Токен проверяется запросом к SourceCraft и хранится зашифрованно.</p>
        </div>
        <div className="flex items-center gap-2">
          {me.token_connected ? <StatusPill tone="ok">подключён</StatusPill> : <StatusPill tone="warn">нужен токен</StatusPill>}
          <HelpButton onClick={onHelp} label="Как подключить SourceCraft" />
        </div>
      </div>

      {me.token_connected ? (
        <div className="p-5 flex flex-col md:flex-row md:items-center gap-3">
          <div className="text-[13px]">
            <div className="font-medium">SourceCraft доступ готов</div>
            <div className="text-muted mt-1">
              {me.token_last_used ? `Последнее использование: ${formatDate(me.token_last_used, true)}` : "Токен будет использован при загрузке списка репозиториев."}
            </div>
          </div>
          <button type="button" onClick={() => void disconnect()} className="btn md:ml-auto">
            Отключить токен
          </button>
        </div>
      ) : (
        <div className="p-5 space-y-4">
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type={showToken ? "text" : "password"}
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="pv1_…"
              autoComplete="off"
              className="flex-1 px-3 py-2 rounded-md border border-line bg-surface text-[13px] font-mono focus-ring"
            />
            <button type="button" onClick={() => setShowToken(!showToken)} className="btn" aria-label={showToken ? "Скрыть токен" : "Показать токен"}>
              {showToken ? "Скрыть" : "Показать"}
            </button>
            <button type="button" onClick={() => void connect()} disabled={token.trim().length < 10 || busy === "token"} className="btn btn-primary">
              {busy === "token" ? "Проверяем…" : "Подключить"}
            </button>
          </div>
          <div className="text-muted text-[12px]">Нужен токен с правом Repository Viewer. Подробная инструкция открывается по кнопке ?.</div>
        </div>
      )}
    </section>
  );
}

function RepoList({
  repos,
  busy,
  onReload,
  onAnalyze,
  onUpload,
}: {
  repos: MyRepo[] | null;
  busy: string | null;
  onReload: () => Promise<void>;
  onAnalyze: (repo: MyRepo) => Promise<void>;
  onUpload: (repo: MyRepo, file: File) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [visibility, setVisibility] = useState<(typeof VISIBILITY_FILTERS)[number]>("all");

  const filtered = useMemo(() => {
    if (!repos) return null;
    const q = query.trim().toLowerCase();
    return repos.filter((repo) => {
      const matchesQuery = !q || repo.full_name.toLowerCase().includes(q) || repo.description.toLowerCase().includes(q);
      const matchesVisibility = visibility === "all" || repo.visibility === visibility;
      return matchesQuery && matchesVisibility;
    });
  }, [repos, query, visibility]);

  return (
    <section className="card overflow-hidden">
      <div className="px-5 py-4 border-b border-line bg-surface-2 space-y-3">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div>
            <div className="text-[12px] text-accent font-medium">Шаг 3</div>
            <h2 className="text-[16px] font-semibold mt-0.5">Репозитории с доступом</h2>
            <p className="text-muted text-[12.5px] mt-1">Анализ запускается токеном пользователя, результаты приватных проектов остаются в личном контуре.</p>
          </div>
          <button type="button" onClick={() => void onReload()} className="btn !py-1.5">
            {busy === "repos" ? "Загружаем…" : "Обновить"}
          </button>
        </div>
        <div className="flex flex-col md:flex-row gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск по org/slug или описанию"
            className="px-3 py-1.5 rounded-md border border-line bg-surface text-[13px] focus-ring md:w-[320px]"
          />
          <div className="flex flex-wrap gap-1.5">
            {VISIBILITY_FILTERS.map((v) => (
              <button key={v} type="button" className="chip" data-active={visibility === v} onClick={() => setVisibility(v)}>
                {v === "all" ? "все" : VISIBILITY[v]}
              </button>
            ))}
          </div>
        </div>
      </div>

      {repos === null ? (
        <div className="p-6 space-y-3">
          <div className="skeleton h-4 w-[260px]" />
          <div className="skeleton h-4 w-[520px] max-w-full" />
        </div>
      ) : repos.length === 0 ? (
        <div className="p-8 text-center">
          <div className="text-[15px] font-medium">Репозитории не найдены</div>
          <p className="text-muted text-[13px] mt-1">Проверьте права токена и членство в организациях SourceCraft.</p>
        </div>
      ) : filtered?.length === 0 ? (
        <div className="p-8 text-center">
          <div className="text-[15px] font-medium">Нет совпадений</div>
          <p className="text-muted text-[13px] mt-1">Измените поиск или фильтр видимости.</p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="tbl min-w-[840px]">
            <thead>
              <tr>
                <th>Репозиторий</th>
                <th>Доступ</th>
                <th>Язык</th>
                <th>Score</th>
                <th>Анализ</th>
                <th className="num">Действия</th>
              </tr>
            </thead>
            <tbody>
              {filtered?.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.total !== null ? (
                      <Link href={`/repo/${r.org}/${r.slug}`} className="link font-medium">
                        {r.full_name}
                      </Link>
                    ) : (
                      <span className="font-medium">{r.full_name}</span>
                    )}
                    {r.description && <div className="text-muted line-clamp-1 max-w-[380px]">{r.description}</div>}
                  </td>
                  <td className="text-muted">{VISIBILITY[r.visibility] ?? r.visibility}</td>
                  <td className="text-muted">{r.language ?? "—"}</td>
                  <td className="font-semibold tabular-nums" style={{ color: scoreColor(r.total) }}>
                    {r.total ?? "—"}
                  </td>
                  <td className="text-muted">{relativeDays(r.last_analyzed_at)}</td>
                  <td className="text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => void onAnalyze(r)}
                      disabled={busy === r.id || r.is_empty}
                      title={r.is_empty ? "Репозиторий пуст" : undefined}
                      className="btn !text-[12.5px] !py-1"
                    >
                      {busy === r.id ? "…" : r.total === null ? "Анализировать" : "Пересчитать"}
                    </button>
                    <label className="btn !text-[12.5px] !py-1 ml-2 cursor-pointer">
                      SARIF/SBOM
                      <input
                        type="file"
                        accept=".json,.sarif"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) void onUpload(r, f);
                          e.target.value = "";
                        }}
                      />
                    </label>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="px-5 py-3 border-t border-line text-muted text-[12px]">
        AppSec-данные учитываются только из SourceCraft Security Bot или загруженных SARIF/SBOM. Собственное сканирование сервис не подменяет.
      </div>
    </section>
  );
}

export function CabinetClient() {
  const params = useSearchParams();
  const oauthError = oauthErrorText(params.get("error"));
  const [me, setMe] = useState<Me | null>(null);
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null);
  const [repos, setRepos] = useState<MyRepo[] | null>(null);
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(oauthError);
  const [notice, setNotice] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const reloadTimer = useRef<number | null>(null);

  const loadMe = useCallback(async () => {
    try {
      setMe(await call<Me>("/api/v1/me"));
    } catch (e) {
      setError(requestError(e));
    }
  }, []);

  const loadAuthConfig = useCallback(async () => {
    try {
      setAuthConfig(await call<AuthConfig>("/api/v1/auth/config"));
    } catch (e) {
      setError(requestError(e));
    }
  }, []);

  const loadRepos = useCallback(async () => {
    setBusy("repos");
    setError(null);
    try {
      setRepos(await call<MyRepo[]>("/api/v1/me/repos"));
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void loadMe();
      void loadAuthConfig();
    }, 0);
    return () => {
      window.clearTimeout(id);
      if (reloadTimer.current !== null) window.clearTimeout(reloadTimer.current);
    };
  }, [loadAuthConfig, loadMe]);

  useEffect(() => {
    if (!me?.authenticated || !me.token_connected) return undefined;
    const id = window.setTimeout(() => void loadRepos(), 0);
    return () => window.clearTimeout(id);
  }, [me?.authenticated, me?.token_connected, loadRepos]);

  async function connect() {
    setBusy("token");
    setError(null);
    setNotice(null);
    try {
      const res = await call<{ sourcecraft_username: string }>("/api/v1/me/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: token.trim() }),
      });
      setToken("");
      setShowToken(false);
      setNotice(`SourceCraft доступ подключён: ${res.sourcecraft_username || "аккаунт подтверждён"}.`);
      await loadMe();
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }

  async function disconnect() {
    setBusy("token");
    setError(null);
    try {
      await call("/api/v1/me/token", { method: "DELETE" });
      setRepos(null);
      setNotice("Токен SourceCraft отключён.");
      await loadMe();
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }

  async function logout() {
    await call("/api/v1/auth/logout", { method: "POST" });
    setRepos(null);
    setNotice(null);
    setError(null);
    await loadMe();
  }

  async function configureOAuth(clientId: string, clientSecret: string, sourcecraftPat: string) {
    setBusy("oauth");
    setError(null);
    setNotice(null);
    try {
      await call("/api/v1/auth/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client_id: clientId.trim() || undefined,
          client_secret: clientSecret.trim() || undefined,
          sourcecraft_pat: sourcecraftPat.trim() || undefined,
        }),
      });
      setNotice("Настройки сервиса сохранены. Теперь можно войти в кабинет.");
      await Promise.all([loadAuthConfig(), loadMe()]);
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }

  async function analyze(repo: MyRepo) {
    setBusy(repo.id);
    setError(null);
    setNotice(null);
    try {
      await call(`/api/v1/me/repos/${repo.org}/${repo.slug}/analyze`, { method: "POST" });
      setNotice(`Анализ ${repo.full_name} поставлен в очередь. Статус обновится автоматически.`);
      if (reloadTimer.current !== null) window.clearTimeout(reloadTimer.current);
      reloadTimer.current = window.setTimeout(() => void loadRepos(), 8000);
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }

  async function upload(repo: MyRepo, file: File) {
    setBusy(repo.id);
    setError(null);
    setNotice(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await call<{ kind: string; findings: number; hint: string }>(
        `/api/v1/me/repos/${repo.org}/${repo.slug}/security-upload`,
        { method: "POST", body: form },
      );
      setNotice(`Загружено: ${res.kind.toUpperCase()}, findings: ${res.findings}. ${res.hint}`);
    } catch (e) {
      setError(requestError(e));
    } finally {
      setBusy(null);
    }
  }

  if (!me) {
    return (
      <div className="space-y-5 max-w-[1080px]">
        <section className="card p-6">
          <div className="skeleton h-6 w-[300px]" />
          <div className="skeleton h-4 w-[620px] max-w-full mt-3" />
        </section>
        {error && <div className="card p-4 text-bad text-[13px]">Личный контур недоступен: {error}</div>}
      </div>
    );
  }

  return (
    <div className="space-y-5 max-w-[1080px]">
      {helpOpen && <HelpModal config={authConfig} onClose={() => setHelpOpen(false)} />}
      <section className="space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
          <div>
            <div className="text-[12px] text-accent font-medium">Мои репозитории</div>
            <h1 className="text-[24px] font-semibold tracking-tight mt-1">Личный контур Repo Health</h1>
            <p className="text-muted mt-2 max-w-[760px]">
              Анализ доступных репозиториев SourceCraft, повторный расчёт Score и загрузка AppSec-артефактов в рамках прав пользователя.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {me.authenticated ? <StatusPill tone="ok">сеанс активен</StatusPill> : <StatusPill tone="muted">требуется вход</StatusPill>}
            <HelpButton onClick={() => setHelpOpen(true)} />
          </div>
        </div>
        <FlowSteps me={me} repos={repos} />
      </section>

      {error && <div className="card p-3.5 text-bad text-[13px] border-bad/25 bg-bad-soft">Не удалось выполнить запрос: {error}</div>}
      {notice && <div className="card p-3.5 text-[13px] border-good/20 bg-good-soft text-good">{notice}</div>}

      {!me.authenticated ? (
        <LoginCard configured={me.oauth_configured} config={authConfig} busy={busy} onConfigure={configureOAuth} onHelp={() => setHelpOpen(true)} />
      ) : (
        <>
          <ProfileCard me={me} onLogout={logout} />
          <TokenCard
            me={me}
            token={token}
            setToken={setToken}
            showToken={showToken}
            setShowToken={setShowToken}
            busy={busy}
            connect={connect}
            disconnect={disconnect}
            onHelp={() => setHelpOpen(true)}
          />
          {me.token_connected && <RepoList repos={repos} busy={busy} onReload={loadRepos} onAnalyze={analyze} onUpload={upload} />}
        </>
      )}
    </div>
  );
}
