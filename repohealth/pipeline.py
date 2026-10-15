"""Пайплайн анализа одного репозитория: Discover → Collect → Snapshot → Score → Recommend → Publish.

Каждый этап идемпотентен. Ошибка одного источника не роняет анализ, а фиксируется в coverage.
"""
from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select

from repohealth.collectors.base import CollectorResult, Context, run_collector
from repohealth.collectors.ci import collect_ci
from repohealth.collectors.code import collect_code
from repohealth.collectors.files import collect_files
from repohealth.collectors.gitstats import collect_git
from repohealth.collectors.issues import collect_issues
from repohealth.collectors.pulls import collect_pulls
from repohealth.collectors.releases import collect_releases
from repohealth.collectors.repo_meta import has_signals, likes_total, parse_repo
from repohealth.collectors.security import collect_security
from repohealth.collectors.tree import collect_tree
from repohealth.config import Settings, get_settings
from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.history import record_point
from repohealth.logging import get_logger
from repohealth.runtime_settings import sourcecraft_service_token
from repohealth.snapshot.models import Coverage, Fact, RepoMeta, Snapshot, SourceStatus, TreeStats
from repohealth.sourcecraft import git as gitmod
from repohealth.sourcecraft.client import ApiError, SourceCraftClient

log = get_logger(__name__)


@dataclass
class AnalysisOutcome:
    run_id: str
    repo_id: str
    status: str
    kind: str
    snapshot_hash: str | None = None
    unchanged: bool = False
    total: float | None = None
    seconds: float = 0.0
    coverage: dict[str, str] | None = None


def decide_kind(meta: RepoMeta, force_full: bool = False) -> str:
    if meta.is_empty:
        return "empty"
    if force_full or has_signals(meta):
        return "full"
    return "light"


def size_class(files: int | None, commits: int | None, clone_bytes: int, settings: Settings) -> str:
    files = max(files or 0, 0)
    commits = max(commits or 0, 0)
    clone_bytes = max(clone_bytes or 0, 0)
    if files >= settings.large_repo_files or commits >= settings.large_repo_commits or clone_bytes >= 500 * 1024 * 1024:
        return "large"
    if files >= 2000 or commits >= 3000:
        return "medium"
    return "small"


def needs_shallow_clone(meta: RepoMeta, tree_result: CollectorResult, settings: Settings) -> bool:
    """Limit Git history when the tree is large or its size cannot be trusted."""
    tree = tree_result.data
    counters = meta.counters or {}
    return (
        counters.get("branches", 0) >= 100
        or counters.get("files", 0) >= settings.large_repo_files
        or counters.get("commits", 0) >= settings.large_repo_commits
        or counters.get("size_bytes", 0) >= 500 * 1024 * 1024
        or tree_result.status != SourceStatus.OK
        or not isinstance(tree, TreeStats)
        or tree.truncated
        or tree.files >= settings.large_repo_files
    )


def _head_sha(client: SourceCraftClient, meta: RepoMeta) -> str | None:
    try:
        for b in client.branches(meta.org, meta.slug, limit=300):
            if b.get("name") == meta.default_branch:
                return (b.get("commit") or {}).get("hash")
    except Exception:  # noqa: BLE001
        return None
    return None


def build_snapshot(client: SourceCraftClient, meta: RepoMeta, kind: str, settings: Settings,
                   security_uploads: list[dict] | None = None, git_token: str | None = None) -> Snapshot:
    """Сбор всех источников и сборка снапшота. Ничего не пишет в БД."""
    ctx = Context(client=client, settings=settings, meta=meta)
    ctx.extra["security_uploads"] = security_uploads or []
    ctx.extra["appsec_token"] = git_token or settings.sourcecraft_api_token or settings.sourcecraft_pat
    results: dict[str, CollectorResult] = {}
    snap = Snapshot(collected_at=datetime.now(UTC), meta=meta)
    snap.facts.append(Fact(key="meta.description", value=meta.description, source="meta",
                           url=meta.web_url, observed_at=snap.collected_at))
    if kind == "empty":
        snap.size_class = "empty"
        snap.coverage = {src: Coverage(status=SourceStatus.NOT_APPLICABLE, note="пустой репозиторий") for src in ("issues", "pulls", "ci", "releases", "tree", "files", "git", "code", "security")}
        return snap

    # 1. Параллельные API-коллекторы (клиент и лимитер потокобезопасны)
    api_collectors = {"issues": collect_issues, "pulls": collect_pulls, "releases": collect_releases, "tree": collect_tree}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(run_collector, name, fn, ctx) for name, fn in api_collectors.items()}
        for name, fut in futures.items():
            results[name] = fut.result()
    tree_data = results["tree"].data
    tree_files = tree_data.files if tree_data else None
    ctx.extra["tree_status"] = results["tree"].status
    ctx.extra["pulls_stats"] = results["pulls"].data

    # 2. Git-клон (только полный анализ)
    if kind == "full":
        shallow_since = settings.git_shallow_since if needs_shallow_clone(meta, results["tree"], settings) else None
        try:
            clone = gitmod.clone_bare(meta.org, meta.slug, meta.default_branch,
                                      git_token or settings.sourcecraft_api_token or settings.sourcecraft_pat, settings.workdir,
                                      host=settings.sc_git_host, shallow_since=shallow_since, timeout=settings.git_clone_timeout_s)
            ctx.clone_path, ctx.clone_shallow = clone.path, clone.shallow
            ctx.extra["clone_seconds"], ctx.extra["clone_bytes"] = clone.seconds, clone.size_bytes
            previous_head = meta.head_sha
            meta.head_sha = clone.head_sha
            if previous_head != meta.head_sha:
                # The branch can move between the metadata read and the clone.
                # Never combine a different tree with code and AppSec on this SHA.
                ctx.extra.pop("tree_paths", None)
                results["tree"] = run_collector("tree", collect_tree, ctx)
                ctx.extra["tree_status"] = results["tree"].status
                tree_files = results["tree"].data.files if results["tree"].data else None
        except gitmod.GitError as exc:
            results["git"] = CollectorResult("git", SourceStatus.UNAVAILABLE, error=str(exc)[:300])
            results["code"] = CollectorResult("code", SourceStatus.UNAVAILABLE, error="клон не выполнен")
    try:
        results["files"] = run_collector("files", collect_files, ctx)
        results["ci"] = run_collector("ci", collect_ci, ctx)
        if ctx.clone_path:
            results["git"] = run_collector("git", collect_git, ctx)
            results["code"] = run_collector("code", collect_code, ctx)
        elif kind == "light":
            results["git"] = CollectorResult("git", SourceStatus.NOT_APPLICABLE, note="облегчённый анализ: без git-истории")
            results["code"] = CollectorResult("code", SourceStatus.NOT_APPLICABLE, note="облегчённый анализ: без сканирования кода")
    finally:
        if ctx.clone_path:
            gitmod.cleanup(ctx.clone_path)
            ctx.clone_path = None
    results["security"] = run_collector("security", collect_security, ctx)

    # 3. Сборка
    for name, res in results.items():
        snap.coverage[name] = res.coverage()
        snap.facts.extend(res.facts)
        if res.data is not None and res.status not in (SourceStatus.UNAVAILABLE,):
            setattr(snap, name, res.data)
    git_commits = snap.git.total_commits if snap.git else None
    snap.size_class = size_class(tree_files, git_commits,
                                 max(ctx.extra.get("clone_bytes", 0), (meta.counters or {}).get("size_bytes", 0)), settings)
    snap.collected_at = datetime.now(UTC)
    return snap


def _upsert_repository(session: Any, meta: RepoMeta) -> m.Repository:
    repo = session.get(m.Repository, meta.id)
    if repo is None or (repo.org_slug, repo.slug) != (meta.org, meta.slug):
        previous = session.scalar(select(m.Repository).where(
            m.Repository.org_slug == meta.org, m.Repository.slug == meta.slug,
        ))
        if previous is not None and previous.id != meta.id:
            # A path can be reused after a SourceCraft repository is recreated.
            # Preserve the old ID and its runs without publishing its old score.
            previous.slug = f"__superseded__{previous.id}"
            previous.is_active = False
            previous.current_score_id = previous.current_snapshot_hash = None
            previous.current_total = previous.current_confidence = previous.current_categories = None
            session.flush()
    if repo is None:
        repo = m.Repository(id=meta.id, org_slug=meta.org, slug=meta.slug, web_url=meta.web_url)
        session.add(repo)
    repo.org_slug, repo.slug, repo.web_url = meta.org, meta.slug, meta.web_url
    repo.description, repo.language, repo.visibility = meta.description, meta.language, meta.visibility
    repo.default_branch, repo.is_empty, repo.is_template = meta.default_branch, meta.is_empty, meta.is_template
    repo.last_updated, repo.counters = meta.last_updated, meta.counters
    repo.rating_value, repo.rating_percentile, repo.reactions = meta.rating_value, meta.rating_percentile, meta.reactions
    repo.likes_total, repo.has_signals = likes_total(meta), has_signals(meta)
    repo.seen_at, repo.is_active = datetime.now(UTC), meta.visibility == "public"
    repo.tier = compute_tier(meta)
    if meta.visibility != "public":
        # A formerly public repository must not retain its public rating after visibility changes.
        repo.current_score_id = repo.current_snapshot_hash = None
        repo.current_total = repo.current_confidence = repo.current_categories = None
    return repo


def compute_tier(meta: RepoMeta) -> str:
    if meta.is_empty:
        return "empty"
    if not has_signals(meta):
        return "no_signal"
    if not meta.last_updated:
        return "cold"
    age = (datetime.now(UTC) - meta.last_updated).days
    return "hot" if age < 7 else "warm" if age < 90 else "cold"


def analyze_repository(org: str, slug: str, trigger: str = "cli", requested_by: str | None = None,
                       force_full: bool = False, token: str | None = None) -> AnalysisOutcome:
    """Полный цикл для одного репозитория с записью в БД. token — токен пользователя для приватных репо."""
    settings = get_settings()
    api_token = token or sourcecraft_service_token(settings=settings)
    shared_result = requested_by is None
    t_start = time.monotonic()
    with SourceCraftClient(api_token, settings.sc_api_base, settings.sc_rate_limit_rps,
                           settings.sc_timeout_s, settings.sc_max_retries, None,
                           getattr(settings, "redis_url", None)) as client:
        meta = parse_repo(client.repo(org, slug))
        meta.head_sha = _head_sha(client, meta)
        kind = decide_kind(meta, force_full)
        with session_scope() as session:
            repo = _upsert_repository(session, meta)
            run = m.AnalysisRun(repo_id=repo.id, trigger=trigger, requested_by=requested_by, kind=kind, status="running", started_at=datetime.now(UTC))
            session.add(run)
            session.flush()
            run_id, repo_id = run.id, repo.id
            previous_hash = repo.current_snapshot_hash
        log.info("analysis.start", repo=f"{org}/{slug}", kind=kind, run_id=run_id)
        try:
            with session_scope() as session:
                # User-supplied artifacts must never alter the public rating or another user's private result.
                uploads = [dict(kind=u.kind, uploaded_at=u.uploaded_at, **u.parsed_summary) for u in
                           session.scalars(select(m.SecurityUpload).where(
                               m.SecurityUpload.repo_id == repo_id,
                               m.SecurityUpload.user_id == requested_by,
                           ))] if requested_by and meta.visibility != "public" else []
            snapshot = build_snapshot(client, meta, kind, settings, security_uploads=uploads, git_token=api_token)
        except Exception as exc:  # noqa: BLE001
            log.exception("analysis.failed", repo=f"{org}/{slug}")
            with session_scope() as session:
                run = session.get(m.AnalysisRun, run_id)
                run.status, run.error, run.finished_at = "failed", str(exc)[:1000], datetime.now(UTC)
                repo = session.get(m.Repository, repo_id)
                if shared_result and meta.visibility == "public":
                    repo.last_run_status = "failed"
            return AnalysisOutcome(run_id, repo_id, "failed", kind, seconds=time.monotonic() - t_start)
        api_requests = client.stats.requests

    content_hash = snapshot.content_hash()
    unchanged = previous_hash == content_hash
    statuses = {k: v.status.value for k, v in snapshot.coverage.items()}
    partial = any(v.status == SourceStatus.UNAVAILABLE for v in snapshot.coverage.values())

    # Score/Recommend: подключаются, когда есть движок методики; без него сохраняем снапшот.
    score_payload = None
    score_error = ""
    try:
        from repohealth.methodology.engine import score_snapshot

        score_payload = score_snapshot(snapshot)
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.exception("score.failed", repo=f"{org}/{slug}", snapshot_hash=content_hash)
        score_error = f"{type(exc).__name__}: {exc}"[:1000]

    with session_scope() as session:
        repo = session.get(m.Repository, repo_id)
        run = session.get(m.AnalysisRun, run_id)
        snap_row = m.Snapshot(repo_id=repo_id, run_id=run_id, collected_at=snapshot.collected_at, content_hash=content_hash,
                              schema_version=snapshot.schema_version, size_class=snapshot.size_class,
                              coverage={k: v.model_dump(mode="json") for k, v in snapshot.coverage.items()},
                              data=snapshot.model_dump(mode="json"))
        session.add(snap_row)
        session.flush()
        run.snapshot_id, run.unchanged, run.source_statuses, run.api_requests = snap_row.id, unchanged, statuses, api_requests
        if score_error:
            partial = True
            run.error = score_error
        run.status, run.finished_at = ("partial" if partial else "done"), datetime.now(UTC)
        if shared_result and meta.visibility == "public":
            repo.last_analyzed_at, repo.last_run_status, repo.analysis_kind = run.finished_at, run.status, kind
        total = None
        if score_payload is not None:
            score_row = m.Score(repo_id=repo_id, snapshot_id=snap_row.id, **score_payload.as_row())
            session.add(score_row)
            session.flush()
            run.score_id = score_row.id
            if shared_result and meta.visibility == "public":
                repo.current_score_id = score_row.id
                repo.current_total, repo.current_confidence, repo.current_categories = score_row.total, score_row.confidence, score_row.categories
                repo.current_snapshot_hash = content_hash
            total = score_row.total
            for rec in score_payload.recommendations:
                session.add(m.Recommendation(score_id=score_row.id, **rec))
            if shared_result and meta.visibility == "public":
                record_point(session, repo, score_row)
    outcome = AnalysisOutcome(run_id, repo_id, "partial" if partial else "done", kind, content_hash, unchanged, total, time.monotonic() - t_start, statuses)
    log.info("analysis.done", repo=f"{org}/{slug}", **{k: v for k, v in outcome.__dict__.items() if k != "coverage"}, coverage=statuses)
    return outcome


def discover_catalog(limit: int | None = None, enqueue: Any | None = None) -> dict[str, int]:
    """Обход каталога и приоритетных организаций; учёт исчезнувших только после полного цикла."""
    if limit is not None:
        return _discover_catalog_unlocked(limit, enqueue)
    # Hold a PostgreSQL transaction-level lock for the entire crawl. A second worker
    # must not advance the same persisted page token or retire repos mid-cycle.
    with session_scope() as guard:
        if guard.bind.dialect.name == "postgresql" and not guard.scalar(
            select(func.pg_try_advisory_xact_lock(0x5248434154414C))
        ):
            log.info("discovery.already_running")
            return {"seen": 0, "new": 0, "changed": 0, "enqueued": 0, "org_added": 0}
        return _discover_catalog_unlocked(limit, enqueue)


def _discover_catalog_unlocked(limit: int | None, enqueue: Any | None) -> dict[str, int]:
    settings = get_settings()
    seen_ids: set[str] = set()
    counts = {"seen": 0, "new": 0, "changed": 0, "enqueued": 0, "org_added": 0}
    started = datetime.now(UTC)
    cycle_started = started
    priority_orgs = tuple(dict.fromkeys(org.strip() for org in settings.discovery_priority_orgs.split(",") if org.strip()))
    failed_orgs: set[str] = set()
    failed_pins: set[str] = set()
    hidden_pins: set[str] = set()
    shrink_guard = False
    guard_reason: str | None = None
    with session_scope() as session:
        run = m.DiscoveryRun(status="running", started_at=started, updated_at=started)
        session.add(run)
        session.flush()
        run_id = run.id
    try:
        with SourceCraftClient(sourcecraft_service_token(settings=settings), settings.sc_api_base,
                               settings.sc_rate_limit_rps, getattr(settings, "sc_timeout_s", 60.0),
                               getattr(settings, "sc_max_retries", 6), None,
                               getattr(settings, "redis_url", None)) as client:
            cycle_started = _crawl_public_catalog(client, limit, started, seen_ids, counts, enqueue, run_id)
            if limit is None:
                for org in priority_orgs:
                    batch = []
                    try:
                        for raw in client.org_repos(org):
                            meta = parse_repo(raw)
                            if meta.id in seen_ids:
                                continue
                            batch.append(meta)
                            if len(batch) >= 200:
                                counts["org_added"] += len(batch)
                                _flush_discovery(batch, seen_ids, counts, enqueue, run_id=run_id, client=client)
                                batch = []
                        if batch:
                            counts["org_added"] += len(batch)
                            _flush_discovery(batch, seen_ids, counts, enqueue, run_id=run_id, client=client)
                    except ApiError as exc:
                        failed_orgs.add(org)
                        log.warning("discovery.org_failed", org=org, status=exc.status)
                with session_scope() as session:
                    pins = session.execute(select(m.CatalogPin.repo_id, m.Repository.org_slug, m.Repository.slug)
                        .join(m.Repository, m.Repository.id == m.CatalogPin.repo_id)).all()
                for repo_id, org, slug in pins:
                    if repo_id in seen_ids:
                        continue
                    try:
                        raw = client.repo(org, slug)
                        if raw.get("visibility") != "public":
                            hidden_pins.add(repo_id)
                            continue
                        meta = parse_repo(raw)
                        if meta.id != repo_id:
                            hidden_pins.add(repo_id)
                            continue
                        _flush_discovery([meta], seen_ids, counts, enqueue, run_id=run_id, client=client)
                        with session_scope() as session:
                            pin = session.get(m.CatalogPin, repo_id)
                            if pin is not None:
                                pin.verified_at = datetime.now(UTC)
                    except ApiError as exc:
                        if exc.status in {403, 404}:
                            hidden_pins.add(repo_id)
                        else:
                            failed_pins.add(repo_id)
                            log.warning("discovery.pin_failed", repo=f"{org}/{slug}", status=exc.status)
                    except Exception:  # noqa: BLE001
                        failed_pins.add(repo_id)
                        log.exception("discovery.pin_failed", repo=f"{org}/{slug}")
        if limit is None:
            with session_scope() as session:
                session.execute(delete(m.CatalogRequest).where(m.CatalogRequest.created_at < started - timedelta(days=7)))
                for repo_id in hidden_pins:
                    repo = session.get(m.Repository, repo_id)
                    if repo is not None:
                        repo.is_active = False
                        repo.current_score_id = repo.current_snapshot_hash = None
                        repo.current_total = repo.current_confidence = repo.current_categories = None
                    pin = session.get(m.CatalogPin, repo_id)
                    if pin is not None:
                        session.delete(pin)
                stmt = select(m.Repository).where(m.Repository.seen_at < cycle_started,
                    m.Repository.is_active.is_(True), m.Repository.visibility == "public")
                if failed_orgs:
                    stmt = stmt.where(m.Repository.org_slug.not_in(failed_orgs))
                if failed_pins:
                    stmt = stmt.where(m.Repository.id.not_in(failed_pins))
                stale = session.scalars(stmt).all()
                # A silently truncated upstream listing must not hide a large part of the rating.
                if len(stale) > 100:
                    total_active = session.scalar(select(func.count()).select_from(m.Repository).where(
                        m.Repository.is_active.is_(True), m.Repository.visibility == "public")) or 0
                    if len(stale) > total_active * 0.05:
                        seen_cycle = session.scalars(select(m.Repository.id).where(
                            m.Repository.seen_at >= cycle_started, m.Repository.visibility == "public")).all()
                        fingerprint = hashlib.sha256("\n".join(sorted(seen_cycle)).encode()).hexdigest()[:16]
                        guard_reason = f"catalog_shrink_guard:{fingerprint}"
                        previous = session.scalar(select(m.DiscoveryRun).where(m.DiscoveryRun.id != run_id)
                            .order_by(m.DiscoveryRun.started_at.desc()).limit(1))
                        shrink_guard = previous is None or previous.stop_reason != guard_reason
                if not shrink_guard:
                    for r in stale:
                        r.is_active = False
                    counts["deactivated"] = len(stale)
                else:
                    log.warning("discovery.shrink_guard", stale=len(stale), seen=counts["seen"])
        partial = limit is not None or bool(failed_orgs) or bool(failed_pins) or shrink_guard
        reason = "limit" if limit is not None else guard_reason if shrink_guard else "priority_org_error" if failed_orgs else "pin_error" if failed_pins else None
        _save_discovery_run(run_id, counts, status=("partial" if partial else "completed"),
                            failed_orgs=failed_orgs, stop_reason=reason)
        if limit is None:
            with session_scope() as session:
                checkpoint = session.get(m.CatalogCheckpoint, "public")
                if checkpoint is not None:
                    checkpoint.page_token = None
                    checkpoint.processed = 0
                    checkpoint.cycle_started_at = datetime.now(UTC)
                    checkpoint.updated_at = checkpoint.cycle_started_at
    except Exception as exc:
        reason = f"HTTP_{exc.status}" if isinstance(exc, ApiError) else type(exc).__name__
        _save_discovery_run(run_id, counts, status="failed", failed_orgs=failed_orgs, stop_reason=reason)
        raise
    log.info("discovery.done", **counts)
    return counts


def _crawl_public_catalog(client: SourceCraftClient, limit: int | None, started: datetime, seen_ids: set[str],
                          counts: dict[str, int], enqueue: Any | None, run_id: str) -> datetime:
    if limit is not None:
        batch: list[RepoMeta] = []
        for raw in client.discover_public_repos(limit=limit):
            batch.append(parse_repo(raw))
            if len(batch) >= 200:
                _flush_discovery(batch, seen_ids, counts, enqueue, run_id=run_id, client=client)
                batch = []
        if batch:
            _flush_discovery(batch, seen_ids, counts, enqueue, run_id=run_id, client=client)
        return started

    page_size = 100
    with session_scope() as session:
        checkpoint = session.get(m.CatalogCheckpoint, "public")
        if checkpoint is None:
            checkpoint = m.CatalogCheckpoint(source="public", page_token=None, cycle_started_at=started,
                                             updated_at=started, processed=0, page_size=page_size)
            session.add(checkpoint)
        elif checkpoint.page_token is None or checkpoint.page_size != page_size:
            checkpoint.page_token = None
            checkpoint.cycle_started_at = started
            checkpoint.processed = 0
            checkpoint.page_size = page_size
            checkpoint.updated_at = started
        token = checkpoint.page_token
        cycle_started = checkpoint.cycle_started_at
    if cycle_started.tzinfo is None:
        cycle_started = cycle_started.replace(tzinfo=UTC)
    restarted = False
    visited_tokens: set[str] = set()
    while True:
        try:
            raw_page, next_token = client.public_repo_page(page_token=token, page_size=page_size)
        except ApiError as exc:
            if token is None or exc.status != 400 or restarted:
                raise
            restarted = True
            token = None
            visited_tokens.clear()
            seen_ids.clear()
            cycle_started = datetime.now(UTC)
            with session_scope() as session:
                checkpoint = session.get(m.CatalogCheckpoint, "public")
                checkpoint.page_token = None
                checkpoint.cycle_started_at = cycle_started
                checkpoint.processed = 0
                checkpoint.updated_at = cycle_started
            log.warning("discovery.cursor_restarted", status=exc.status)
            continue
        if next_token and (next_token == token or next_token in visited_tokens):
            raise ApiError(200, "pagination_loop", "SourceCraft repeated a catalog page token")
        batch = [parse_repo(raw) for raw in raw_page]
        if batch:
            _flush_discovery(batch, seen_ids, counts, enqueue, run_id=run_id, client=client)
        with session_scope() as session:
            checkpoint = session.get(m.CatalogCheckpoint, "public")
            checkpoint.page_token = next_token
            checkpoint.processed += len(raw_page)
            checkpoint.updated_at = datetime.now(UTC)
        if next_token is None:
            return cycle_started
        visited_tokens.add(next_token)
        token = next_token


def _save_discovery_run(run_id: str, counts: dict[str, int], *, status: str | None = None,
                        failed_orgs: set[str] | None = None, stop_reason: str | None = None) -> None:
    with session_scope() as session:
        run = session.get(m.DiscoveryRun, run_id)
        if run is None:
            return
        run.updated_at = datetime.now(UTC)
        for key in ("seen", "new", "changed", "org_added", "deactivated"):
            setattr(run, key, counts.get(key, 0))
        if status is not None:
            run.status = status
            run.finished_at = run.updated_at
            run.failed_orgs = sorted(failed_orgs or ())
            run.stop_reason = stop_reason


def _flush_discovery(batch: list[RepoMeta], seen_ids: set[str], counts: dict[str, int], enqueue: Any | None,
                     run_id: str | None = None, client: SourceCraftClient | None = None) -> None:
    with session_scope() as session:
        existing = {r.id: r for r in session.scalars(select(m.Repository).where(m.Repository.id.in_([b.id for b in batch])))}
        for meta in batch:
            counts["seen"] += 1
            prev = existing.get(meta.id)
            if client is not None and (prev is None or (prev.org_slug, prev.slug) != (meta.org, meta.slug)):
                path_owner = session.scalar(select(m.Repository).where(
                    m.Repository.org_slug == meta.org, m.Repository.slug == meta.slug,
                ))
                if path_owner is not None and path_owner.id != meta.id:
                    # A catalog page can still list a superseded ID. The direct
                    # repository endpoint identifies the current owner of the path.
                    try:
                        current = client.repo(meta.org, meta.slug)
                    except ApiError as exc:
                        log.warning("discovery.path_unverified", repo=f"{meta.org}/{meta.slug}", status=exc.status)
                        continue
                    if str(current.get("id")) != meta.id:
                        log.info("discovery.stale_path_entry", repo=f"{meta.org}/{meta.slug}", repo_id=meta.id)
                        continue
            seen_ids.add(meta.id)
            metadata_changed = (prev is not None and
                                (prev.last_updated != meta.last_updated or prev.counters != meta.counters))
            needs_analysis = prev is None or metadata_changed or prev.current_snapshot_hash is None
            if prev is None:
                counts["new"] += 1
            elif metadata_changed:
                counts["changed"] += 1
            _upsert_repository(session, meta)
            if needs_analysis and enqueue is not None and not meta.is_empty:
                enqueue(meta.org, meta.slug)
                counts["enqueued"] += 1
    if run_id is not None:
        _save_discovery_run(run_id, counts)
