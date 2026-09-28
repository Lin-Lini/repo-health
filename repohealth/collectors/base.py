from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from repohealth.config import Settings
from repohealth.logging import get_logger
from repohealth.snapshot.models import Coverage, Fact, RepoMeta, SourceStatus
from repohealth.sourcecraft.client import AccessDenied, ApiError, NotFound, SourceCraftClient

log = get_logger(__name__)


@dataclass
class Context:
    client: SourceCraftClient
    settings: Settings
    meta: RepoMeta
    clone_path: Path | None = None
    clone_shallow: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def org(self) -> str:
        return self.meta.org

    @property
    def slug(self) -> str:
        return self.meta.slug

    def url(self, suffix: str = "") -> str:
        return f"{self.meta.web_url}{suffix}"


@dataclass
class CollectorResult:
    source: str
    status: SourceStatus
    data: Any = None
    completeness: float = 1.0
    note: str = ""
    error: str = ""
    seconds: float = 0.0
    facts: list[Fact] = field(default_factory=list)

    def coverage(self) -> Coverage:
        return Coverage(status=self.status, completeness=self.completeness, note=self.note, error=self.error, seconds=round(self.seconds, 3))


def fact(key: str, value: Any, source: str, url: str = "") -> Fact:
    return Fact(key=key, value=value, source=source, url=url, observed_at=datetime.now(UTC))


def run_collector(name: str, fn: Callable[[Context], CollectorResult], ctx: Context) -> CollectorResult:
    """Единая обёртка: тайминг и перевод исключений в статусы покрытия."""
    t0 = time.monotonic()
    try:
        result = fn(ctx)
    except AccessDenied as exc:
        result = CollectorResult(name, SourceStatus.ACCESS_RESTRICTED, error=str(exc)[:300], note="нет права на чтение источника")
    except NotFound as exc:
        result = CollectorResult(name, SourceStatus.NOT_APPLICABLE, error=str(exc)[:300])
    except ApiError as exc:
        result = CollectorResult(name, SourceStatus.UNAVAILABLE, error=str(exc)[:300])
    except Exception as exc:  # noqa: BLE001
        log.exception("collector.failed", collector=name, repo=f"{ctx.org}/{ctx.slug}")
        result = CollectorResult(name, SourceStatus.UNAVAILABLE, error=f"{type(exc).__name__}: {exc}"[:300])
    result.seconds = time.monotonic() - t0
    log.info("collector.done", collector=name, repo=f"{ctx.org}/{ctx.slug}", status=result.status, seconds=round(result.seconds, 2))
    return result


def parse_dt(value: Any) -> datetime | None:
    if not value or not isinstance(value, str) or value.startswith("0001-"):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
