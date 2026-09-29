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
  return <span className={`pill inline-flex items-center gap-1.5 ${cls}`}><span className="score-dot status-dot" aria-hidden="true" />{children}</span>;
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

function HelpModal({ onClose }: { onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4 py-6">
      <button type="button" aria-label="Закрыть" className="absolute inset-0 bg-ink/38" onClick={onClose} />
      <section role="dialog" aria-modal="true" aria-labelledby="cabinet-help-title" className="card cabinet-help relative w-full max-w-[680px] max-h-[calc(100dvh-48px)] overflow-y-auto shadow-xl">
        <div className="px-5 sm:px-6 py-5 border-b border-line bg-surface-2 flex items-start justify-between gap-3">
          <div>
            <div className="text-[11px] text-accent font-semibold uppercase tracking-[0.12em]">Личный кабинет</div>
            <h2 id="cabinet-help-title" className="text-[20px] font-semibold mt-1 tracking-tight">Как открыть свои репозитории</h2>
            <p className="text-[12.5px] text-muted mt-1.5">Понадобятся вход через Яндекс ID и доступ к SourceCraft.</p>
          </div>
          <button ref={closeRef} type="button" onClick={onClose} className="cabinet-help-close focus-ring" aria-label="Закрыть подсказку">
            <span aria-hidden="true">×</span>
          </button>
        </div>
        <div className="p-5 sm:p-6 text-[13px]">
          <div className="cabinet-help-steps">
            {[
              { number: "01", title: "Войдите через Яндекс ID", body: "Это ваш личный кабинет. Вход не даёт сервису прав на репозитории." },
              { number: "02", title: "Подключите SourceCraft", body: "Создайте персональный токен с правом чтения и вставьте его в поле доступа." },
              { number: "03", title: "Выберите репозиторий", body: "Список доступных вам проектов появится в кабинете. Запустите анализ нужного проекта." },
            ].map((step) => <div className="cabinet-help-step" key={step.number}>
              <span className="cabinet-help-step-number">{step.number}</span>
              <div><h3 className="font-semibold text-[13.5px]">{step.title}</h3><p className="mt-1 text-muted leading-relaxed">{step.body}</p></div>
            </div>)}
          </div>
          <div className="cabinet-help-note">
            <span className="font-semibold text-ink">Доступ под вашим контролем</span>
            <p className="mt-1 text-muted">Токен хранится на сервере в зашифрованном виде. Его можно отключить здесь же, в кабинете.</p>
          </div>
          <div className="flex justify-end mt-5"><button type="button" className="btn btn-primary" onClick={onClose}>Перейти к настройке</button></div>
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

function LoginCard({ configured }: { configured: boolean }) {
  return (
    <section className="card p-6 space-y-4">
      <div>
        <div className="text-[12px] text-accent font-medium">Шаг 1</div>
        <h2 className="text-[20px] font-semibold tracking-tight mt-1">Войти через Яндекс ID</h2>
      </div>
      <p className="text-muted max-w-[620px]">
        Кабинет привязывает результаты анализа к вашему аккаунту и скрывает приватные репозитории от остальных.
      </p>
      {configured ? (
        <a href={`${API_BASE}/auth/yandex/login`} className="btn btn-primary">
          Продолжить через Яндекс ID
        </a>
      ) : (
        <div className="rounded-lg border border-warn/25 bg-warn-soft px-3.5 py-3 text-[13px] text-warn">
          Вход пока недоступен. Администратор сервиса настраивает Яндекс ID на сервере.
        </div>
      )}
    </section>
  );
}

function ProfileCard({ me, onLogout }: { me: Me; onLogout: () => Promise<void> }) {
  const [failedAvatar, setFailedAvatar] = useState<string | null>(null);
  const avatarUrl = me.user?.avatar_url ?? "";
  const name = (me.user?.display_name || me.user?.login || "").trim();
  const words = name.split(/\s+/).filter(Boolean);
  const initials = (words.length > 1 ? `${words[0][0]}${words[1][0]}` : Array.from(name).slice(0, 2).join(""))
    .toLocaleUpperCase("ru-RU");
  return (
    <section className="card p-4 flex items-center gap-3">
      {avatarUrl && failedAvatar !== avatarUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={avatarUrl} alt="" onError={() => setFailedAvatar(avatarUrl)} className="size-10 rounded-full border border-line object-cover" />
      ) : (
        <div aria-hidden="true" className="size-10 shrink-0 rounded-full border border-accent/25 bg-accent-soft text-accent grid place-items-center text-[13px] font-bold tracking-wide">
          {initials || "?"}
        </div>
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
}: {
  me: Me;
  token: string;
  setToken: (v: string) => void;
  showToken: boolean;
  setShowToken: (v: boolean) => void;
  busy: string | null;
  connect: () => Promise<void>;
  disconnect: () => Promise<void>;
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
          <div className="text-muted text-[12px]">Нужен токен с правом Repository Viewer. Инструкция открывается через справку вверху страницы.</div>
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
  onAnalyzeByPath,
  onUpload,
}: {
  repos: MyRepo[] | null;
  busy: string | null;
  onReload: () => Promise<void>;
  onAnalyze: (repo: MyRepo) => Promise<void>;
  onAnalyzeByPath: (path: string) => Promise<void>;
  onUpload: (repo: MyRepo, file: File) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [manualPath, setManualPath] = useState("");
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
                    {r.visibility !== "public" && <label className="btn !text-[12.5px] !py-1 ml-2 cursor-pointer">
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
                    </label>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <details className="group border-t border-line px-5 py-3 text-[12.5px]">
        <summary className="cursor-pointer text-accent hover:text-ink focus-ring w-fit transition-colors">
          Нет нужного репозитория в списке?
        </summary>
        <p className="mt-2 text-muted max-w-[640px]">
          SourceCraft может не включить проект из другой организации. Укажите его адрес — сервис проверит доступ вашим токеном перед запуском анализа.
        </p>
        <form className="mt-3 flex flex-wrap gap-2" onSubmit={(event) => {
          event.preventDefault();
          void onAnalyzeByPath(manualPath);
        }}>
          <label className="sr-only" htmlFor="manual-repo-path">Адрес репозитория SourceCraft</label>
          <input id="manual-repo-path" value={manualPath} onChange={(event) => setManualPath(event.target.value)}
            placeholder="org/slug" autoComplete="off"
            className="min-w-0 flex-1 max-w-[360px] px-3 py-1.5 rounded-md border border-line bg-surface text-[13px] focus-ring" />
          <button type="submit" disabled={busy === "manual"} className="btn !py-1.5">
            {busy === "manual" ? "Проверяем…" : "Запустить анализ"}
          </button>
        </form>
      </details>

      <div className="px-5 py-3 border-t border-line text-muted text-[12px]">
        Для безопасности сервис проверяет завершённый скан SourceCraft AppSec текущего коммита. Для закрытых проектов можно добавить SARIF/SBOM; источник такой выгрузки сервис не подтверждает.
      </div>
    </section>
  );
}

export function CabinetClient() {
  const params = useSearchParams();
  const oauthError = oauthErrorText(params.get("error"));
  const [me, setMe] = useState<Me | null>(null);
  const [repos, setRepos] = useState<MyRepo[] | null>(null);
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(oauthError);
  const [notice, setNotice] = useState<string | null>(null);
  const [manualReport, setManualReport] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const reloadTimer = useRef<number | null>(null);

  const loadMe = useCallback(async () => {
    try {
      setMe(await call<Me>("/api/v1/me"));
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
    }, 0);
    return () => {
      window.clearTimeout(id);
      if (reloadTimer.current !== null) window.clearTimeout(reloadTimer.current);
    };
  }, [loadMe]);

  useEffect(() => {
    if (!me?.authenticated || !me.token_connected) return undefined;
    const id = window.setTimeout(() => void loadRepos(), 0);
    return () => window.clearTimeout(id);
  }, [me?.authenticated, me?.token_connected, loadRepos]);

  async function connect() {
    setBusy("token");
    setError(null);
    setNotice(null);
    setManualReport(null);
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
    setManualReport(null);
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
    setManualReport(null);
    setError(null);
    await loadMe();
  }


  async function analyze(repo: MyRepo) {
    setBusy(repo.id);
    setError(null);
    setNotice(null);
    setManualReport(null);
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

  async function analyzeByPath(path: string) {
    const value = path.trim();
    const normalized = value.startsWith("https://sourcecraft.dev/")
      ? value.slice("https://sourcecraft.dev/".length).replace(/\/$/, "") : value;
    const parts = normalized.split("/");
    if (parts.length !== 2 || parts.some((part) => !/^[\p{L}\p{N}._-]+$/u.test(part))) {
      setError("Укажите адрес в формате org/slug или ссылку на репозиторий sourcecraft.dev.");
      return;
    }
    const [org, slug] = parts;
    setBusy("manual");
    setError(null);
    setNotice(null);
    setManualReport(null);
    try {
      await call(`/api/v1/me/repos/${encodeURIComponent(org)}/${encodeURIComponent(slug)}/analyze`, { method: "POST" });
      setNotice(`Доступ к ${org}/${slug} подтверждён. Анализ поставлен в очередь.`);
      setManualReport(`/repo/${encodeURIComponent(org)}/${encodeURIComponent(slug)}`);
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
    setManualReport(null);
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
      {helpOpen && <HelpModal onClose={() => setHelpOpen(false)} />}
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
      {notice && <div className="card p-3.5 text-[13px] border-good/20 bg-good-soft text-good">
        {notice}{manualReport && <Link href={manualReport} className="ml-2 underline underline-offset-2">Открыть результат после завершения →</Link>}
      </div>}

      {!me.authenticated ? (
        <LoginCard configured={me.oauth_configured} />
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
          />
          {me.token_connected && <RepoList repos={repos} busy={busy} onReload={loadRepos} onAnalyze={analyze}
            onAnalyzeByPath={analyzeByPath} onUpload={upload} />}
        </>
      )}
    </div>
  );
}
