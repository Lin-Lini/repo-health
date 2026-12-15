"""Метрики активности из git-истории: коммиты, авторы, bus factor, антинакрутка."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import AuthorRec, GitStats, SourceStatus
from repohealth.sourcecraft import git as gitmod

STOP_SUBJECTS = {"update", "fix", "wip", ".", "commit", "changes", "upd", "test", "merge"}


def collect_git(ctx: Context) -> CollectorResult:
    if not ctx.clone_path:
        return CollectorResult("git", SourceStatus.UNAVAILABLE, GitStats(), error="клон не выполнен")
    repo = ctx.clone_path
    now = datetime.now(UTC)
    window = ctx.settings.history_window_days
    commits = list(gitmod.iter_commits(repo, since=f"{window}.days"))
    shallow = gitmod.is_shallow(repo)
    stats = GitStats(shallow=shallow, window_days=window, commits_in_window=len(commits), clone_seconds=ctx.extra.get("clone_seconds", 0.0), clone_bytes=ctx.extra.get("clone_bytes", 0))
    stats.total_commits = None if shallow else gitmod.commit_count(repo)
    # Measure an actual file change, not an empty commit or a subjective subject.
    candidates = [c for c in commits if c.files_changed > 0 and not c.is_merge and c.authored_at <= now]
    if not candidates:
        candidates = [c for c in gitmod.iter_commits(repo, max_count=1000)
                      if c.files_changed > 0 and not c.is_merge and c.authored_at <= now]
    stats.last_change_at = max((c.authored_at for c in candidates), default=None)
    stats.last_change_checked = stats.last_change_at is not None
    change_fact = fact("git.last_change_at", stats.last_change_at.isoformat() if stats.last_change_at else None,
                       "git", ctx.url(f"/-/commits/{ctx.meta.default_branch}"))
    if not commits:
        # Возможно, история старше окна: берём последний коммит без ограничения
        last = next(iter(gitmod.iter_commits(repo, max_count=1)), None)
        if last:
            stats.last_commit_at = last.authored_at
        return CollectorResult("git", SourceStatus.PARTIAL if shallow else SourceStatus.OK, stats,
                               facts=[change_fact], note="нет коммитов в окне анализа")
    commits.sort(key=lambda c: c.authored_at)
    stats.first_commit_in_window_at = commits[0].authored_at
    stats.last_commit_at = commits[-1].authored_at
    d90, d180, d365 = now - timedelta(days=90), now - timedelta(days=180), now - timedelta(days=365)

    # Залпы: >20 коммитов одного автора за 10 минут считаются одним осмысленным
    by_author_times: dict[str, list[datetime]] = defaultdict(list)
    for c in commits:
        by_author_times[c.author_key].append(c.authored_at)
    burst_shas: set[str] = set()
    for key, times in by_author_times.items():
        times.sort()
        i = 0
        for j in range(len(times)):
            while times[j] - times[i] > timedelta(minutes=10):
                i += 1
            if j - i + 1 > 20:
                burst_shas.update(c.sha for c in commits if c.author_key == key and times[i] <= c.authored_at <= times[j])

    authors_365: Counter[str] = Counter()
    names: dict[str, str] = {}
    bots: set[str] = set()
    authors_180: set[str] = set()
    for c in commits:
        y365 = c.authored_at >= d365
        y90 = c.authored_at >= d90
        empty = c.files_changed == 0 and not c.is_merge
        burst = c.sha in burst_shas
        stop = c.subject.strip().lower() in STOP_SUBJECTS
        meaningful = not empty and not c.is_merge and not burst and not stop
        if y90:
            stats.commits_90d += 1
            stats.meaningful_commits_90d += int(meaningful)
        if y365:
            stats.commits_365d += 1
            stats.meaningful_commits_365d += int(meaningful)
            stats.empty_commits_365d += int(empty)
            stats.merge_commits_365d += int(c.is_merge)
            stats.burst_commits_365d += int(burst)
            stats.bot_commits_365d += int(c.is_bot)
            if not c.is_merge:
                authors_365[c.author_key] += 1
                names[c.author_key] = c.author_name
                if c.is_bot:
                    bots.add(c.author_key)
        if c.authored_at >= d180 and not c.is_merge:
            authors_180.add(c.author_key)
    stats.authors_180d = len(authors_180)
    stats.authors_365d = len(authors_365)
    human = {k: v for k, v in authors_365.items() if k not in bots}
    stats.human_authors_365d = len(human)
    if human:
        total = sum(human.values())
        acc, bus = 0, 0
        for _, n in sorted(human.items(), key=lambda kv: -kv[1]):
            acc += n
            bus += 1
            if acc >= total / 2:
                break
        stats.bus_factor_365d = bus
    stats.top_authors_365d = [AuthorRec(key=k[:3] + "***" if "@" in k else k, name=names.get(k, k), commits=n, is_bot=k in bots)
                              for k, n in authors_365.most_common(10)]
    if stats.commits_365d:
        share_meaningful = stats.meaningful_commits_365d / max(stats.commits_365d - stats.merge_commits_365d, 1)
        share_multi = sum(1 for v in authors_365.values() if v > 1) / max(len(authors_365), 1)
        share_not_burst = 1 - stats.burst_commits_365d / stats.commits_365d
        stats.activity_authenticity = round(min(1.0, 0.5 * share_meaningful + 0.2 * share_multi + 0.3 * share_not_burst), 3)
    facts = [
        change_fact,
        fact("git.last_commit_at", stats.last_commit_at.isoformat() if stats.last_commit_at else None, "git", ctx.url(f"/-/commits/{ctx.meta.default_branch}")),
        fact("git.meaningful_commits_90d", stats.meaningful_commits_90d, "git", ctx.url(f"/-/commits/{ctx.meta.default_branch}")),
        fact("git.human_authors_365d", stats.human_authors_365d, "git", ctx.url()),
        fact("git.bus_factor_365d", stats.bus_factor_365d, "git", ctx.url()),
        fact("git.activity_authenticity", stats.activity_authenticity, "git", ctx.url()),
    ]
    note = "история усечена (shallow)" if shallow else ""
    return CollectorResult("git", SourceStatus.PARTIAL if shallow else SourceStatus.OK, stats, completeness=0.8 if shallow else 1.0, note=note, facts=facts)
