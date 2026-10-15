"""Неизменяемый снапшот фактов о репозитории.

Снапшот — единственный вход методики. Всё, что показывается пользователю, должно быть выводимо из него.
Каждый раздел заполняется своим коллектором; отсутствие раздела фиксируется в coverage со статусом и причиной.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1"


class SourceStatus(StrEnum):
    OK = "ok"                      # данные собраны полностью
    PARTIAL = "partial"            # собраны с усечением (капы, таймауты) — completeness < 1
    NOT_APPLICABLE = "not_applicable"  # у репозитория нет такой сущности (нет issues, нет CI-конфига)
    ACCESS_RESTRICTED = "access_restricted"  # API вернул 403 (например, cicd/runs чужого репо)
    UNAVAILABLE = "unavailable"    # ошибка источника; анализ частичный, повтор запланирован


class Coverage(BaseModel):
    status: SourceStatus
    completeness: float = 1.0
    note: str = ""
    error: str = ""
    seconds: float = 0.0


class Fact(BaseModel):
    """Подтверждающий факт: то, на что ссылаются метрики и рекомендации."""

    key: str
    value: Any = None
    source: str
    url: str = ""
    observed_at: datetime | None = None


class RepoMeta(BaseModel):
    id: str
    org: str
    slug: str
    web_url: str
    default_branch: str = "main"
    description: str = ""
    language: str | None = None
    visibility: str = "public"
    is_empty: bool = False
    is_template: bool = False
    is_fork: bool = False
    last_updated: datetime | None = None
    counters: dict[str, int] = Field(default_factory=dict)
    rating_value: float = 0.0
    rating_percentile: int | None = None
    reactions: dict[str, int] = Field(default_factory=dict)
    external_links: list[str] = Field(default_factory=list)
    head_sha: str | None = None


class IssueRec(BaseModel):
    slug: str
    status_type: str  # initial / in_progress / completed / cancelled / unknown
    status_slug: str = ""
    priority: str = ""
    author: str = ""
    assignee: str = ""
    labels: int = 0
    created_at: datetime
    updated_at: datetime | None = None
    closed_at: datetime | None = None
    first_response_hours: float | None = None  # первый комментарий не автора
    comments: int | None = None
    comments_complete: bool = False  # old snapshots cannot prove an unanswered issue
    response_checked: bool = False  # non-author, identifiable, non-bot responses checked


class IssuesStats(BaseModel):
    total_seen: int = 0
    open: int = 0
    closed: int = 0
    cancelled: int = 0
    items: list[IssueRec] = Field(default_factory=list)
    comments_sampled: int = 0


class PullRec(BaseModel):
    slug: str
    status: str
    author: str = ""
    created_at: datetime
    updated_at: datetime | None = None
    merged_by: str = ""
    reviewers: int | None = None
    approvals: int | None = None
    comments: int | None = None
    appsec_comments: int | None = None
    ci_workflows: list[dict[str, Any]] | None = None  # из merge-checks
    merge_check_status: str | None = None
    has_conflicts: bool | None = None


class PullsStats(BaseModel):
    total_seen: int = 0
    by_status: dict[str, int] = Field(default_factory=dict)
    items: list[PullRec] = Field(default_factory=list)
    detailed: int = 0


class RunRec(BaseModel):
    slug: str
    status: str
    event_type: str = ""
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    workflows: list[str] = Field(default_factory=list)


class CIStats(BaseModel):
    config_present: bool | None = None
    config_workflows: list[str] = Field(default_factory=list)
    config_triggers: list[str] = Field(default_factory=list)
    runs: list[RunRec] = Field(default_factory=list)          # только если есть право listCIFlux
    pr_workflow_statuses: list[dict[str, Any]] = Field(default_factory=list)  # из merge-checks PR


class ReleaseRec(BaseModel):
    tag: str
    status: str
    released_at: datetime | None = None
    is_pre_release: bool = False


class ReleasesStats(BaseModel):
    items: list[ReleaseRec] = Field(default_factory=list)
    tags_total: int = 0
    latest_tag_at: datetime | None = None


class TreeStats(BaseModel):
    files: int = 0
    dirs: int = 0
    truncated: bool = False
    root_entries: list[str] = Field(default_factory=list)
    has_sourcecraft_dir: bool = False
    sourcecraft_files: list[str] = Field(default_factory=list)
    top_extensions: dict[str, int] = Field(default_factory=dict)
    test_paths: int = 0


class ReadmeFeatures(BaseModel):
    present: bool = False
    length: int = 0
    headings: int = 0
    sections: list[str] = Field(default_factory=list)  # install/run/build/test/usage/license/contributing
    content_detection_version: int = 0
    content_sections: list[str] | None = None  # None: legacy detector checked headings only
    has_badges: bool = False
    has_code_blocks: bool = False


class FilesStats(BaseModel):
    inventory_complete: bool = True
    readme_readable: bool = True
    readme: ReadmeFeatures = Field(default_factory=ReadmeFeatures)
    license_present: bool = False
    license_spdx: str | None = None
    contributing: bool = False
    codeowners: bool = False
    changelog: bool = False
    security_md: bool = False
    review_config: bool = False
    branch_policy: bool = False
    ci_config: bool = False
    ci_config_valid: bool | None = None  # content checked; None on legacy/unreadable snapshots
    dependency_manifests: list[str] = Field(default_factory=list)
    lockfiles: list[str] = Field(default_factory=list)
    lockfile_required_manifests: list[str] | None = None  # None у старых снимков без проверки подпроектов
    unlocked_manifests: list[str] = Field(default_factory=list)
    run_instructions: bool = False   # Makefile / docker-compose / Dockerfile / скрипты запуска
    linters: list[str] = Field(default_factory=list)
    editorconfig: bool = False
    gitignore: bool = False


class AuthorRec(BaseModel):
    key: str
    name: str
    commits: int
    is_bot: bool = False


class GitStats(BaseModel):
    shallow: bool = False
    total_commits: int | None = None      # None если shallow и история усечена
    commits_in_window: int = 0
    window_days: int = 730
    last_commit_at: datetime | None = None
    last_change_at: datetime | None = None
    last_change_checked: bool = False
    first_commit_in_window_at: datetime | None = None
    commits_90d: int = 0
    commits_365d: int = 0
    meaningful_commits_90d: int = 0
    meaningful_commits_365d: int = 0
    empty_commits_365d: int = 0
    merge_commits_365d: int = 0
    burst_commits_365d: int = 0
    bot_commits_365d: int = 0
    authors_180d: int = 0
    authors_365d: int = 0
    human_authors_365d: int = 0
    bus_factor_365d: int | None = None
    top_authors_365d: list[AuthorRec] = Field(default_factory=list)
    activity_authenticity: float = 1.0
    hot_files_share_365d: float | None = None
    clone_seconds: float = 0.0
    clone_bytes: int = 0


class CodeStats(BaseModel):
    files_scanned: int = 0
    files_skipped_large: int = 0
    truncated: bool = False
    code_lines: int = 0
    lines_by_language: dict[str, int] = Field(default_factory=dict)
    todo_total: int = 0
    todo_by_kind: dict[str, int] = Field(default_factory=dict)
    todo_files: int = 0
    todo_old_180d: int | None = None
    todo_blamed: int = 0
    todo_examples: list[dict[str, Any]] = Field(default_factory=list)
    test_files: int = 0
    nonempty_test_files: int = 0
    test_content_checked: bool = False
    test_definition_files: int | None = None
    test_detection_complete: bool = False
    test_lines: int = 0
    large_files: int = 0
    binary_files: int = 0


class SecurityFinding(BaseModel):
    severity: str = "unknown"
    kind: str = ""       # sast / sca / secret
    status: str = "open"
    title: str = ""
    location: str = ""
    detected_at: datetime | None = None
    resolved_at: datetime | None = None


class SecurityStats(BaseModel):
    source: str = ""     # pr_comments / sarif_upload / sbom_upload / api
    findings: list[SecurityFinding] = Field(default_factory=list)
    open_by_severity: dict[str, int] = Field(default_factory=dict)
    resolved_90d: int = 0
    open_secrets: int = 0
    last_scan_at: datetime | None = None
    scanning_enabled: bool | None = None
    current_head_unverified: bool = False
    prior_open_count: int = 0
    verified_commit_sha: str | None = None
    open_findings_complete: bool = False


class Snapshot(BaseModel):
    schema_version: str = SCHEMA_VERSION
    collector_version: str = "0.1.0"
    collected_at: datetime
    meta: RepoMeta
    coverage: dict[str, Coverage] = Field(default_factory=dict)
    issues: IssuesStats | None = None
    pulls: PullsStats | None = None
    ci: CIStats | None = None
    releases: ReleasesStats | None = None
    tree: TreeStats | None = None
    files: FilesStats | None = None
    git: GitStats | None = None
    code: CodeStats | None = None
    security: SecurityStats | None = None
    facts: list[Fact] = Field(default_factory=list)
    size_class: str = "small"  # small / medium / large / empty

    VOLATILE: ClassVar[set[str]] = {"collected_at", "coverage", "facts"}

    def content_hash(self) -> str:
        """Хеш содержательной части: одинаковые данные → одинаковый hash независимо от времени сбора."""
        payload = self.model_dump(mode="json", exclude=self.VOLATILE)
        # The methodology reads source status: a complete list and a capped
        # list with the same first records are different evidence. Durations,
        # transient errors, and textual notes are not part of that evidence.
        payload["source_statuses"] = {name: item.status.value for name, item in self.coverage.items()}
        for section in ("git",):
            if payload.get(section):
                payload[section].pop("clone_seconds", None)
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    def source_status(self, source: str) -> SourceStatus | None:
        cov = self.coverage.get(source)
        return cov.status if cov else None
