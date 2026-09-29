from __future__ import annotations

import base64
import os
import secrets
import warnings
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Базовые настройки сервиса; пользовательские токены подключаются через интерфейс."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # SourceCraft
    sourcecraft_api_token: str = Field(default="", alias="SOURCECRAFT_API_TOKEN")
    sourcecraft_pat: str = Field(default="", alias="SOURCECRAFT_PAT")
    sourcecraft_webhook_keys: str = Field(default="{}", alias="SOURCECRAFT_WEBHOOK_KEYS")
    sc_api_base: str = "https://api.sourcecraft.tech"
    sc_git_host: str = "git.sourcecraft.dev"
    sc_raw_base: str = "https://raw.sourcecraft.tech"
    sc_appsec_base: str = "https://appsec.sourcecraft.tech"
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

    # AI-разбор опирается на сохранённые публичные факты и не участвует в Score.
    yandex_ai_api_key: str = Field(default="", alias="YANDEX_AI_API_KEY")
    yandex_ai_folder_id: str = Field(default="", alias="YANDEX_AI_FOLDER_ID")
    yandex_ai_model: str = Field(default="yandexgpt/latest", alias="YANDEX_AI_MODEL")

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
    # Optional deployment-specific supplement for organizations omitted by the global catalog.
    # The standard product must discover the whole public SourceCraft catalog without a case-specific default.
    discovery_priority_orgs: str = Field(default="", alias="SC_DISCOVERY_PRIORITY_ORGS")
    screening_minutes: int = 5
    screening_batch: int = 200
    screening_per_tier: int = 40
    screening_min_confidence: float = 0.6
    max_pending_default: int = Field(default=24, alias="MAX_PENDING_DEFAULT")
    max_pending_heavy: int = Field(default=4, alias="MAX_PENDING_HEAVY")
    manual_cooldown_minutes: int = 10


def _read_instance_secrets(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def _write_instance_secrets(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        "# Стабильные ключи экземпляра Repo Health.\n"
        "# Файл создаётся автоматически, не коммитьте его и сохраняйте volume WORKDIR между рестартами.\n"
        + "\n".join(f"{key}={value}" for key, value in values.items())
        + "\n"
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)


def _ensure_instance_secret(settings: Settings, attr: str, env_name: str, current: dict[str, str], created: list[str]) -> None:
    if getattr(settings, attr):
        return
    if current.get(env_name):
        setattr(settings, attr, current[env_name])
        return
    value = base64.b64encode(os.urandom(32)).decode() if env_name == "TOKEN_ENCRYPTION_KEY" else secrets.token_urlsafe(32)
    current[env_name] = value
    setattr(settings, attr, value)
    created.append(env_name)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    instance_file = Path(settings.workdir) / "instance_secrets.env"
    current = _read_instance_secrets(instance_file)
    created: list[str] = []
    _ensure_instance_secret(settings, "session_secret", "SESSION_SECRET", current, created)
    _ensure_instance_secret(settings, "token_encryption_key", "TOKEN_ENCRYPTION_KEY", current, created)
    if created:
        _write_instance_secrets(instance_file, current)
        warnings.warn(
            "Не заданы " + ", ".join(created) + ": ключи созданы в " + str(instance_file) + ". "
            "Сохраняйте WORKDIR между рестартами сервиса.",
            RuntimeWarning,
            stacklevel=2,
        )
    return settings
