"""Фабрика снапшотов для контрольных сценариев методики (ТЗ 6.8)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from repohealth.snapshot.models import (
    CIStats,
    CodeStats,
    Coverage,
    FilesStats,
    GitStats,
    IssueRec,
    IssuesStats,
    PullRec,
    PullsStats,
    ReadmeFeatures,
    ReleaseRec,
    ReleasesStats,
    RepoMeta,
    RunRec,
    SecurityFinding,
    SecurityStats,
    Snapshot,
    SourceStatus,
    TreeStats,
)

NOW = datetime(2026, 9, 22, 12, 0, tzinfo=UTC)


def ok(note: str = "") -> Coverage:
    return Coverage(status=SourceStatus.OK, note=note)


def na(note: str = "") -> Coverage:
    return Coverage(status=SourceStatus.NOT_APPLICABLE, note=note)


def healthy(**overrides) -> Snapshot:
    """Эталонно здоровый проект: все шесть категорий с данными."""
    d = NOW
    issues = [IssueRec(slug=str(i), status_type="completed", created_at=d - timedelta(days=30 + i), updated_at=d - timedelta(days=20 + i),
                       closed_at=d - timedelta(days=20 + i), first_response_hours=6.0, comments=2, labels=1) for i in range(8)]
    issues += [IssueRec(slug=str(10 + i), status_type="initial", created_at=d - timedelta(days=3 + i), updated_at=d - timedelta(days=1 + i),
                        first_response_hours=10.0, comments=1, labels=1, assignee="dev") for i in range(3)]
    pulls = [PullRec(slug=str(i), status="merged", author=f"dev{i % 3}", created_at=d - timedelta(days=5 + i * 7), updated_at=d - timedelta(days=4 + i * 7),
                     merged_by="lead", reviewers=1, approvals=1, comments=2, appsec_comments=0, ci_workflows=[{"workflow": "ci", "status": "success", "disabled": False}]) for i in range(12)]
    runs = [RunRec(slug=str(i), status="success", event_type="push", created_at=d - timedelta(days=i, minutes=10), started_at=d - timedelta(days=i, minutes=10),
                   finished_at=d - timedelta(days=i, minutes=10) + timedelta(minutes=6), workflows=["ci"]) for i in range(20)]
    snap = Snapshot(
        collected_at=d,
        meta=RepoMeta(id="h", org="org", slug="healthy", web_url="https://sourcecraft.dev/org/healthy", description="A well maintained library for parsing things", language="Python"),
        coverage={k: ok() for k in ("issues", "pulls", "ci", "releases", "tree", "files", "git", "code", "security")},
        issues=IssuesStats(total_seen=len(issues), open=3, closed=8, items=issues, comments_sampled=len(issues)),
        pulls=PullsStats(total_seen=12, by_status={"merged": 12}, items=pulls, detailed=12),
        ci=CIStats(config_present=True, config_workflows=["ci"], config_triggers=["push", "pull_request"], runs=runs),
        releases=ReleasesStats(items=[ReleaseRec(tag="v1.2.0", status="published", released_at=d - timedelta(days=20))], tags_total=5, latest_tag_at=d - timedelta(days=20)),
        tree=TreeStats(files=300, dirs=30, root_entries=["README.md", "LICENSE", "src", "tests"], test_paths=40),
        files=FilesStats(readme=ReadmeFeatures(present=True, length=3000, headings=8, sections=["description", "install", "run", "build", "test", "usage", "license"], has_code_blocks=True),
                         license_present=True, license_spdx="MIT", contributing=True, codeowners=True, changelog=True, review_config=True, branch_policy=True,
                         ci_config=True, dependency_manifests=["pyproject.toml"], lockfiles=["poetry.lock"], run_instructions=True, linters=["ruff", "pre-commit"], editorconfig=True),
        git=GitStats(total_commits=800, commits_in_window=400, last_commit_at=d - timedelta(days=2), commits_90d=60, commits_365d=250, meaningful_commits_90d=55,
                     meaningful_commits_365d=230, authors_180d=5, authors_365d=6, human_authors_365d=6, bus_factor_365d=3, activity_authenticity=0.95),
        code=CodeStats(files_scanned=280, code_lines=20000, lines_by_language={"Python": 20000}, todo_total=10, todo_files=6, todo_old_180d=2, todo_blamed=10, test_files=40, test_lines=4000),
        security=SecurityStats(source="upload", findings=[SecurityFinding(severity="low", kind="sast", status="resolved", resolved_at=d - timedelta(days=10))], last_scan_at=d - timedelta(days=1)),
        size_class="medium",
    )
    snap.files.readme.content_detection_version = 2
    snap.files.readme.content_sections = list(snap.files.readme.sections)
    snap.code.nonempty_test_files = snap.code.test_files
    snap.code.test_content_checked = True
    snap.code.test_definition_files = snap.code.test_files
    snap.code.test_detection_complete = True
    snap.files.ci_config_valid = snap.files.ci_config
    snap.meta.head_sha = "fixture-head"
    snap.security.scanning_enabled = True
    snap.security.verified_commit_sha = snap.meta.head_sha
    snap.security.open_findings_complete = True
    snap.git.last_change_at = snap.git.last_commit_at
    snap.git.last_change_checked = True
    for k, v in overrides.items():
        setattr(snap, k, v)
    return snap


def with_coverage(snap: Snapshot, **statuses: Coverage) -> Snapshot:
    snap.coverage.update(statuses)
    return snap
