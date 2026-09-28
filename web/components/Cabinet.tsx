"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE, formatDate, relativeDays, scoreColor } from "@/lib/api";

interface Me {
  authenticated: boolean;
  oauth_configured: boolean;
  redirect_uri?: string;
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

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "include", ...init });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((body as { detail?: string }).detail ?? `HTTP ${res.status}`);
  return body as T;
}

function FlowSteps({ me, repos }: { me: Me; repos: MyRepo[] | null }) {
  const steps = [
    {
      title: "Вход",
      state: me.authenticated ? "готово" : "нужно войти",
      active: !me.authenticated,
    },
    {
      title: "Доступ SourceCraft",
      state: me.token_connected ? "токен подключён" : "нужен токен",
      active: me.authenticated && !me.token_connected,
    },
    {
      title: "Анализ",
      state: repos ? `${repos.length} реп.` : "список появится здесь",
      active: Boolean(me.authenticated && me.token_connected),
    },
  ];
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
      {steps.map((step, i) => (
        <div key={step.title} className="step-tile" data-active={step.active}>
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

export function CabinetClient() {
  const [me, setMe] = useState<Me | null>(null);
  const [repos, setRepos] = useState<MyRepo[] | null>(null);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const reloadTimer = useRef<number | null>(null);

  const loadMe = useCallback(async () => {
    try {
      setMe(await call<Me>("/api/v1/me"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "ошибка");
    }
  }, []);

  const loadRepos = useCallback(async () => {
    setBusy("repos");
    setError(null);
    try {
      setRepos(await call<MyRepo[]>("/api/v1/me/repos"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "ошибка");
    } finally {
      setBusy(null);
    }
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => void loadMe(), 0);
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
    try {
      const res = await call<{ sourcecraft_username: string }>("/api/v1/me/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: token.trim() }),
      });
      setToken("");
      setNotice(`Токен подключён, аккаунт SourceCraft: ${res.sourcecraft_username}`);
      await loadMe();
    } catch (e) {
      setError(e instanceof Error ? e.message : "ошибка");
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
      setNotice(`Анализ ${repo.full_name} поставлен в очередь. Результат появится через несколько секунд.`);
      if (reloadTimer.current !== null) window.clearTimeout(reloadTimer.current);
      reloadTimer.current = window.setTimeout(() => void loadRepos(), 8000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "ошибка");
    } finally {
      setBusy(null);
    }
  }

  async function upload(repo: MyRepo, file: File) {
    setBusy(repo.id);
    setError(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await call<{ kind: string; findings: number; hint: string }>(
        `/api/v1/me/repos/${repo.org}/${repo.slug}/security-upload`,
        { method: "POST", body: form },
      );
      setNotice(`Загружено: ${res.kind.toUpperCase()}, findings: ${res.findings}. ${res.hint}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "ошибка");
    } finally {
      setBusy(null);
    }
  }

  if (!me) return <p className="text-muted">Загружаем…</p>;

  return (
    <div className="space-y-5 max-w-[1000px]">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">Мои репозитории</h1>
        <p className="text-muted mt-1">
          Войдите через Яндекс ID и подключите персональный токен SourceCraft, чтобы анализировать собственные проекты,
          включая приватные. Результаты приватных репозиториев видны только вам.
        </p>
      </div>

      <FlowSteps me={me} repos={repos} />

      {error && <div className="card p-3 text-bad text-[13px]">Ошибка: {error}</div>}
      {notice && <div className="card p-3 text-[13px]">{notice}</div>}

      {!me.authenticated ? (
        <div className="card p-6 space-y-3">
          <h2 className="text-[16px] font-semibold">Шаг 1. Вход через Яндекс ID</h2>
          {me.oauth_configured ? (
            <a
              href={`${API_BASE}/auth/yandex/login`}
              className="btn btn-primary"
            >
              Войти через Яндекс ID
            </a>
          ) : (
            <div className="text-[13px] text-muted space-y-2">
              <p>
                На этом стенде вход через Яндекс ID не настроен: не заданы <code className="font-mono">YANDEX_OAUTH_CLIENT_ID</code> и{" "}
                <code className="font-mono">YANDEX_OAUTH_CLIENT_SECRET</code>.
              </p>
              <p>
                Зарегистрируйте приложение на{" "}
                <a className="link" href="https://oauth.yandex.ru/client/new" target="_blank" rel="noreferrer">
                  oauth.yandex.ru
                </a>
                , выберите права <code className="font-mono">login:info</code> и <code className="font-mono">login:email</code>, укажите
                Redirect URI <code className="font-mono">{me.redirect_uri ?? `${API_BASE}/auth/yandex/callback`}</code> и перезапустите
                сервис с этими переменными.
              </p>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="card p-4 flex items-center gap-3">
            {me.user?.avatar_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={me.user.avatar_url} alt="" className="size-9 rounded-full" />
            ) : (
              <div className="size-9 rounded-full bg-line" />
            )}
            <div>
              <div className="font-medium">{me.user?.display_name}</div>
              <div className="text-muted text-[12.5px]">
                Яндекс ID: {me.user?.login}
                {me.user?.sourcecraft_username && ` · SourceCraft: ${me.user.sourcecraft_username}`}
              </div>
            </div>
            <button
              type="button"
              onClick={async () => {
                await call("/api/v1/auth/logout", { method: "POST" });
                setRepos(null);
                await loadMe();
              }}
              className="ml-auto text-[12.5px] text-muted hover:text-ink underline"
            >
              выйти
            </button>
          </div>

          <div className="card p-4 space-y-3">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-[15px] font-semibold">Персональный токен SourceCraft</h2>
                <p className="text-muted text-[12.5px] mt-1">Нужен только для репозиториев, доступных вашему аккаунту.</p>
              </div>
              {me.token_connected && <span className="pill bg-good-soft text-good border-good/20">подключён</span>}
            </div>
            {me.token_connected ? (
              <div className="flex items-center gap-3 text-[13px]">
                {me.token_last_used && <span className="text-muted">последнее использование: {formatDate(me.token_last_used, true)}</span>}
                <button
                  type="button"
                  onClick={async () => {
                    await call("/api/v1/me/token", { method: "DELETE" });
                    setRepos(null);
                    await loadMe();
                  }}
                  className="ml-auto text-muted hover:text-ink underline text-[12.5px]"
                >
                  отключить
                </button>
              </div>
            ) : (
              <>
                <p className="text-muted text-[13px]">
                  SourceCraft не выдаёт сторонним приложениям токен по OAuth, поэтому доступ к вашим репозиториям даёт
                  персональный токен. Создайте его в SourceCraft: Домой → Доступ → Персональные токены доступа, права
                  «Repository Viewer» достаточно. Токен хранится в зашифрованном виде и используется только в ваших задачах.
                </p>
                <div className="flex gap-2">
                  <input
                    type="password"
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    placeholder="Вставьте токен"
                    className="flex-1 px-2.5 py-1.5 rounded-md border border-line bg-surface text-[13px] font-mono focus-ring"
                  />
                  <button
                    type="button"
                    onClick={connect}
                    disabled={token.trim().length < 10 || busy === "token"}
                    className="btn btn-primary"
                  >
                    {busy === "token" ? "Проверяем…" : "Подключить"}
                  </button>
                </div>
              </>
            )}
          </div>

          {me.token_connected && (
            <div className="card overflow-hidden">
              <div className="px-4 py-3 bg-surface-2 border-b border-line flex items-center gap-3">
                <span className="font-medium text-[14px]">Доступные репозитории</span>
                <button type="button" onClick={loadRepos} className="btn !text-[12.5px] !py-1 ml-auto">
                  обновить
                </button>
                {busy === "repos" && <span className="text-muted text-[12.5px]">загружаем…</span>}
              </div>
              {repos === null ? (
                <div className="p-6 text-muted text-[13px]">Загружаем список…</div>
              ) : repos.length === 0 ? (
                <div className="p-6 text-muted text-[13px]">
                  По этому токену не нашлось репозиториев. Проверьте, что токен выдан с доступом к нужным репозиториям.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="tbl min-w-[760px]">
                    <thead>
                      <tr>
                        <th>Репозиторий</th>
                        <th>Видимость</th>
                        <th>Язык</th>
                        <th>Score</th>
                        <th>Анализ</th>
                        <th className="num">Действия</th>
                      </tr>
                    </thead>
                    <tbody>
                      {repos.map((r) => (
                        <tr key={r.id}>
                          <td>
                            {r.total !== null ? (
                              <Link href={`/repo/${r.org}/${r.slug}`} className="link font-medium">
                                {r.full_name}
                              </Link>
                            ) : (
                              <span className="font-medium">{r.full_name}</span>
                            )}
                            {r.description && <div className="text-muted line-clamp-1 max-w-[340px]">{r.description}</div>}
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
                              onClick={() => analyze(r)}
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
                                  if (f) void upload(r, f);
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
              <div className="px-4 py-2.5 border-t border-line text-muted text-[12px]">
                Категория «Безопасность» считается только по данным AppSec SourceCraft. Если сканирование включено, выгрузите
                SARIF или SBOM на странице Security вашего репозитория и загрузите файл здесь — после повторного анализа
                категория перестанет быть «Нет данных».
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
