from __future__ import annotations

import warnings
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Все настройки сервиса. Источник: переменные окружения и .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # SourceCraft
    sourcecraft_pat: str = Field(default="", alias="SOURCECRAFT_PAT")
    sc_api_base: str = "https://api.sourcecraft.tech"
    sc_git_host: str = "git.sourcecraft.dev"
    sc_raw_base: str = "https://raw.sourcecraft.tech"
    sc_rate_limit_rps: float = Field(default=8.0, alias="SC_RATE_LIMIT_RPS")
    sc_timeout_s: float = 60.0
    sc_max_retries: int = 6

    # Инфраструктура
    database_url: str = Field(
        default="postgresql+psycopg://repohealth:repohealth@localhost:5432/repohealth", alias="DATABASE_URL"
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    workdir: Path = Field(default=Path("./workdir"), alias="WORKDIR")
    # Адрес фронтенда: ссылки в бейджах и возврат пользователя после входа
    public_base_url: str = Field(default="http://localhost:3000", alias="PUBLIC_BASE_URL")
    # Адрес самого API: на него Яндекс ID возвращает код авторизации
    api_base_url: str = Field(default="http://localhost:8000", alias="API_BASE_URL")

    # Безопасность
    token_encryption_key: str = Field(default="", alias="TOKEN_ENCRYPTION_KEY")
    session_secret: str = Field(default="", alias="SESSION_SECRET")
    yandex_oauth_client_id: str = Field(default="", alias="YANDEX_OAUTH_CLIENT_ID")
    yandex_oauth_client_secret: str = Field(default="", alias="YANDEX_OAUTH_CLIENT_SECRET")

    # Капы сбора данных (см. ТЗ 4.2–4.3)
    cap_issues: int = 500
    cap_issue_comments_issues: int = 60
    cap_pulls: int = 300
    cap_pull_detail: int = 40
    cap_ci_runs: int = 100
    cap_tree_pages: int = 100
    cap_code_files: int = 30_000
    cap_code_file_bytes: int = 1_000_000
    cap_todo_blame_lines: int = 300
    large_repo_files: int = 10_000
    large_repo_commits: int = 20_000
    git_clone_timeout_s: int = 600
    git_shallow_since: str = "2.years"
    history_window_days: int = 730

    # Планировщик (часы)
    tier_hot_hours: int = 12
    tier_warm_hours: int = 24
    tier_cold_hours: int = 168
    discovery_hours: int = 6
    screening_minutes: int = 20
    screening_batch: int = 200
    screening_per_tier: int = 40
    screening_min_confidence: float = 0.6
    manual_cooldown_minutes: int = 10


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    generated = []
    if not settings.session_secret:
        import secrets

        settings.session_secret = secrets.token_urlsafe(32)
        generated.append("SESSION_SECRET")
    if not settings.token_encryption_key:
        import base64
        import os

        settings.token_encryption_key = base64.b64encode(os.urandom(32)).decode()
        generated.append("TOKEN_ENCRYPTION_KEY")
    if generated:
        # Сгенерированные на лету ключи живут до перезапуска процесса: сессии обнулятся,
        # а сохранённые токены пользователей перестанут расшифровываться. Для сервиса задайте их явно.
        warnings.warn(
            "Не заданы " + ", ".join(generated) + ": ключи сгенерированы на время работы процесса. "
            "Для постоянного сервиса задайте их в .env, иначе после перезапуска пользователям придётся входить заново "
            "и подключать токен SourceCraft повторно.",
            RuntimeWarning,
            stacklevel=2,
        )
    return settings
