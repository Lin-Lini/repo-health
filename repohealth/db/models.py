"""Схема БД (PostgreSQL). Снапшоты и результаты оценки хранятся в JSONB, исходный код — никогда."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB, "postgresql")


class Base(DeclarativeBase):
    pass


def _uuid() -> str:
    return str(uuid.uuid4())


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("org_slug", "slug", name="uq_repo_org_slug"), Index("ix_repo_lang_active", "language", "is_active"))

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # uuid SourceCraft
    # Слаги в SourceCraft бывают длинными (встречаются под 250 символов), поэтому запас взят с избытком
    org_slug: Mapped[str] = mapped_column(String(300), index=True)
    slug: Mapped[str] = mapped_column(String(300))
    web_url: Mapped[str] = mapped_column(String(1000))
    description: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str | None] = mapped_column(String(100), nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), default="public")
    default_branch: Mapped[str] = mapped_column(String(200), default="main")
    is_empty: Mapped[bool] = mapped_column(Boolean, default=False)
    is_template: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)   # присутствует в каталоге
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    counters: Mapped[dict] = mapped_column(JSONType, default=dict)
    rating_value: Mapped[float] = mapped_column(Float, default=0.0)
    rating_percentile: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reactions: Mapped[dict] = mapped_column(JSONType, default=dict)
    likes_total: Mapped[int] = mapped_column(Integer, default=0, index=True)
    has_signals: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    tier: Mapped[str] = mapped_column(String(20), default="cold", index=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    current_score_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    current_snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_total: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    current_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_categories: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    analysis_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)  # full / light / empty

    runs: Mapped[list[AnalysisRun]] = relationship(back_populates="repository")


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # schedule / screening / manual / user / webhook / cli
    requested_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="full")
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued/running/done/partial/failed
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source_statuses: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    score_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    unchanged: Mapped[bool] = mapped_column(Boolean, default=False)
    api_requests: Mapped[int] = mapped_column(Integer, default=0)

    repository: Mapped[Repository] = relationship(back_populates="runs")


class AnalysisClaim(Base):
    """Persistent reservation before a public repository is sent to Redis."""

    __tablename__ = "analysis_claims"

    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), primary_key=True)
    queue_name: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnalysisDispatch(Base):
    """Transactional delivery record for a public analysis reserved in PostgreSQL."""

    __tablename__ = "analysis_dispatches"

    repo_id: Mapped[str] = mapped_column(ForeignKey("analysis_claims.repo_id"), primary_key=True)
    trigger: Mapped[str] = mapped_column(String(20))
    force_full: Mapped[bool] = mapped_column(Boolean, default=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class WebhookPush(Base):
    """Latest signed push per repository, retained until its SHA is observed."""

    __tablename__ = "webhook_pushes"

    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), primary_key=True)
    after_sha: Mapped[str] = mapped_column(String(40))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DiscoveryRun(Base):
    """Progress of one catalog traversal, independent of individual repo updates."""

    __tablename__ = "discovery_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    status: Mapped[str] = mapped_column(String(20), index=True)  # running/completed/partial/failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen: Mapped[int] = mapped_column(Integer, default=0)
    new: Mapped[int] = mapped_column(Integer, default=0)
    changed: Mapped[int] = mapped_column(Integer, default=0)
    org_added: Mapped[int] = mapped_column(Integer, default=0)
    deactivated: Mapped[int] = mapped_column(Integer, default=0)
    failed_orgs: Mapped[list] = mapped_column(JSONType, default=list)
    stop_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)


class CatalogCheckpoint(Base):
    """Opaque SourceCraft page token for a public catalog cycle across worker restarts."""

    __tablename__ = "catalog_checkpoints"

    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    page_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    cycle_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed: Mapped[int] = mapped_column(Integer, default=0)
    page_size: Mapped[int] = mapped_column(Integer, default=100)


class CatalogRequest(Base):
    """Rate limiting for public requests to add missing SourceCraft repositories."""

    __tablename__ = "catalog_requests"
    __table_args__ = (Index("ix_catalog_request_actor_time", "actor_hash", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    actor_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CatalogPin(Base):
    """Public repo supplied by a visitor and reverified outside the global listing."""

    __tablename__ = "catalog_pins"

    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), primary_key=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (Index("ix_snapshot_repo_time", "repo_id", "collected_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"))
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    schema_version: Mapped[str] = mapped_column(String(10))
    size_class: Mapped[str] = mapped_column(String(10))
    coverage: Mapped[dict] = mapped_column(JSONType)
    data: Mapped[dict] = mapped_column(JSONType)  # полный Snapshot (model_dump)


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (Index("ix_score_repo_time", "repo_id", "computed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"))
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("snapshots.id"))
    methodology_version: Mapped[str] = mapped_column(String(20))
    total: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    coverage_pct: Mapped[float] = mapped_column(Float, default=0.0)
    categories: Mapped[dict] = mapped_column(JSONType)
    explanation: Mapped[dict] = mapped_column(JSONType)
    strengths: Mapped[list] = mapped_column(JSONType, default=list)
    weaknesses: Mapped[list] = mapped_column(JSONType, default=list)
    flags: Mapped[list] = mapped_column(JSONType, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    score_id: Mapped[str] = mapped_column(ForeignKey("scores.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(30))
    priority: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(300))
    problem: Mapped[str] = mapped_column(Text)
    why: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONType, default=list)
    expected_delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_note: Mapped[str] = mapped_column(Text, default="")
    effort: Mapped[str] = mapped_column(String(10), default="medium")


class AiSummary(Base):
    """Кеш сводки для конкретного Score; изменение Score создаёт другой ключ."""

    __tablename__ = "ai_summaries"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    score_id: Mapped[str] = mapped_column(ForeignKey("scores.id"), index=True)
    state: Mapped[str] = mapped_column(String(20))  # pending / ready
    data: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ScoreHistory(Base):
    __tablename__ = "score_history"
    __table_args__ = (UniqueConstraint("repo_id", "day", name="uq_history_repo_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    day: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    total: Mapped[float | None] = mapped_column(Float, nullable=True)
    categories: Mapped[dict] = mapped_column(JSONType)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    methodology_version: Mapped[str] = mapped_column(String(20))


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    yandex_id: Mapped[str] = mapped_column(String(64), unique=True)
    login: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200), default="")
    avatar_url: Mapped[str] = mapped_column(String(500), default="")
    sourcecraft_username: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserCredential(Base):
    __tablename__ = "user_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20), default="sourcecraft_pat")
    encrypted_token: Mapped[str] = mapped_column(Text().with_variant(String, "postgresql"))
    scopes: Mapped[str] = mapped_column(String(200), default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PrivateAnalysis(Base):
    """Связь персонального результата с пользователем: видит только он."""

    __tablename__ = "private_analyses"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    repo_id: Mapped[str] = mapped_column(String(64))


class SecurityUpload(Base):
    __tablename__ = "security_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    kind: Mapped[str] = mapped_column(String(10))  # sarif / sbom
    parsed_summary: Mapped[dict] = mapped_column(JSONType)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RuntimeSetting(Base):
    """Настройки, задаваемые через интерфейс после развёртывания."""

    __tablename__ = "runtime_settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
