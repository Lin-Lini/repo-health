"""Explain a metric with the source inputs retained in an immutable snapshot.

Older snapshots often have a calculated score but no dedicated collector Fact for
an aggregate. This view-time ledger shows its saved inputs without rewriting the
snapshot or pretending that the current SourceCraft page is the old observation.
"""
from __future__ import annotations

from typing import Any

INPUTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "security.open_weighted": ("security", ("source", "last_scan_at", "verified_commit_sha", "open_findings_complete", "findings")),
    "security.open_critical": ("security", ("source", "last_scan_at", "verified_commit_sha", "open_findings_complete", "findings")),
    "security.resolved_ratio_90d": ("security", ("source", "last_scan_at", "verified_commit_sha", "open_findings_complete", "findings")),
    "security.open_secrets": ("security", ("source", "last_scan_at", "verified_commit_sha", "open_findings_complete", "findings")),
    "security.scan_fresh": ("security", ("source", "last_scan_at")),
    "code.todo_density": ("code", ("todo_total", "code_lines", "truncated")),
    "code.todo_old_share": ("code", ("todo_old_180d", "todo_blamed", "truncated")),
    "code.heavy_files_share": ("code", ("large_files", "binary_files", "files_scanned", "files_skipped_large")),
    "code.tests_ratio": ("code", ("test_files", "test_definition_files", "test_detection_complete", "test_lines", "code_lines", "truncated")),
    "code.lockfile": ("files", ("dependency_manifests", "lockfiles", "unlocked_manifests", "inventory_complete")),
    "code.linter_count": ("files", ("linters", "inventory_complete")),
    "code.quality_tooling": ("files", ("linters", "editorconfig", "inventory_complete")),
    "activity.days_since_last_commit": ("git", ("last_commit_at", "last_change_at", "last_change_checked")),
    "activity.meaningful_commits_90d": ("git", ("meaningful_commits_90d",)),
    "activity.human_authors_365d": ("git", ("human_authors_365d",)),
    "activity.bus_factor": ("git", ("bus_factor_365d", "commits_365d", "top_authors_365d")),
    "activity.authenticity": ("git", ("activity_authenticity", "commits_365d", "bot_commits_365d", "burst_commits_365d")),
    "activity.merged_prs_90d": ("pulls", ("by_status", "items")),
    "activity.pr_authors_365d": ("pulls", ("by_status", "items")),
    "activity.release_recency_days": ("releases", ("items", "latest_tag_at")),
    "docs.readme_quality": ("files", ("readme", "readme_readable")),
    "docs.readme_length": ("files", ("readme", "readme_readable")),
    "docs.license": ("files", ("license_present", "license_spdx", "inventory_complete")),
    "docs.practices": ("files", ("contributing", "codeowners", "changelog", "security_md")),
    "docs.sourcecraft_policies": ("files", ("review_config", "branch_policy")),
    "docs.run_instructions": ("files", ("run_instructions", "inventory_complete")),
    "docs.description": ("meta", ("description",)),
    "ci.config_present": ("files", ("ci_config", "ci_config_valid", "inventory_complete")),
    "ci.pr_trigger": ("ci", ("config_triggers", "runs", "pr_workflow_statuses")),
    "ci.success_rate": ("ci", ("runs", "pr_workflow_statuses")),
    "ci.last_status_ok": ("ci", ("runs", "pr_workflow_statuses")),
    "ci.recent_failures": ("ci", ("runs", "pr_workflow_statuses")),
    "ci.flakiness": ("ci", ("runs", "pr_workflow_statuses")),
    "ci.duration_median_min": ("ci", ("runs",)),
    "issues.response_within_7d": ("issues", ("comments_sampled", "items")),
    "issues.stale_share": ("issues", ("open", "items")),
    "issues.first_response_median_h": ("issues", ("comments_sampled", "items")),
    "issues.close_median_days": ("issues", ("closed", "items")),
    "issues.backlog_trend": ("issues", ("total_seen", "closed", "items")),
    "issues.triage_usage": ("issues", ("total_seen", "items")),
}

SOURCE_PATH = {
    "security": "/security/overview", "git": "/-/commits/{branch}", "pulls": "/pulls",
    "releases": "/releases", "ci": "/cicd/runs", "issues": "/issues",
    "code": "/-/tree/{branch}", "files": "/-/tree/{branch}", "meta": "",
}
SOURCE_LABEL = {
    "security": "Безопасность", "git": "Коммиты", "pulls": "Pull requests",
    "releases": "Релизы", "ci": "CI/CD", "issues": "Задачи",
    "code": "Код", "files": "Файлы", "meta": "Описание проекта",
}


def _compact(value: Any) -> Any:
    if isinstance(value, list):
        # A representative sample is labelled as such; the original complete
        # normalized section is still available in the API snapshot.
        return {"count": len(value), "sample": [_compact(item) for item in value[:5]]}
    if isinstance(value, dict):
        return {key: _compact(val) for key, val in value.items() if key not in {"message", "name"}}
    return value


def missing_metric_facts(repo: dict[str, Any], score: dict[str, Any] | None,
                         snapshot: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Return derived facts and metric→fact keys for metrics lacking collector evidence."""
    if not score or not snapshot:
        return [], {}
    sections = snapshot.get("sections") or {}
    original = {fact.get("key") for fact in snapshot.get("facts") or []}
    facts: list[dict[str, Any]] = []
    links: dict[str, str] = {}
    for category in ((score.get("explanation") or {}).get("categories") or {}).values():
        for metric in category.get("metrics", []):
            if metric.get("norm") is None or any(key in original for key in metric.get("evidence", [])):
                continue
            metric_id = metric["id"]
            spec = INPUTS.get(metric_id)
            if not spec:
                continue
            section, fields = spec
            source = sections.get(section)
            if not isinstance(source, dict):
                continue
            inputs = {field: _compact(source[field]) for field in fields if field in source}
            if not inputs:
                continue
            key = f"metric.{metric_id}"
            captured_meta = sections.get("meta") or {}
            branch = captured_meta.get("default_branch") or repo.get("default_branch") or "main"
            base_url = captured_meta.get("web_url") or repo["web_url"]
            url = f"{base_url}{SOURCE_PATH[section].format(branch=branch)}"
            facts.append({"key": key, "title": f"Основание: {metric.get('title') or metric_id}",
                          "value": {"result": metric.get("raw"), "saved_inputs": inputs},
                          "source": f"Данные на дату анализа · {SOURCE_LABEL[section]}", "url": url,
                          "observed_at": snapshot.get("collected_at")})
            links[metric_id] = key
    return facts, links


def missing_recommendation_facts(repo: dict[str, Any], snapshot: dict[str, Any] | None,
                                 recommendations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recover rule evidence from saved inputs of older snapshots.

    Rules added after a snapshot was captured may name a collector fact that was
    not recorded yet. A SourceCraft link alone is not evidence of that old
    observation, so the view exposes the exact retained input instead.
    """
    if not snapshot:
        return []
    sections = snapshot.get("sections") or {}
    existing = {fact.get("key") for fact in snapshot.get("facts") or []}
    keys = {item["key"] for rec in recommendations for item in rec.get("evidence") or []
            if isinstance(item, dict) and isinstance(item.get("key"), str)}
    meta = sections.get("meta") or {}
    branch = meta.get("default_branch") or repo.get("default_branch") or "main"
    base_url = meta.get("web_url") or repo["web_url"]
    facts: list[dict[str, Any]] = []
    for key in sorted(keys - existing):
        section: str
        value: Any
        path: str
        if key in {"files.tooling", "files.dependencies"}:
            section = "files"
            source = sections.get(section)
            file_coverage = (snapshot.get("coverage") or {}).get("files") or {}
            # Early snapshots had no inventory_complete field, but a successful
            # git-backed collector inspected the whole tracked tree.
            complete = source.get("inventory_complete") is True if isinstance(source, dict) else False
            legacy_complete = (isinstance(source, dict) and "inventory_complete" not in source
                               and file_coverage.get("status") == "ok" and file_coverage.get("note") == "git")
            if not complete and not legacy_complete:
                continue
            fields = ("linters", "editorconfig", "inventory_complete") if key == "files.tooling" else (
                "dependency_manifests", "lockfiles", "unlocked_manifests", "inventory_complete")
            value = {field: _compact(source[field]) for field in fields if field in source}
            if legacy_complete:
                value["inventory_source"] = "полное дерево Git"
            path = SOURCE_PATH[section]
        elif key in {"releases.count", "tags.count"}:
            section = "releases"
            source = sections.get(section)
            if not isinstance(source, dict):
                continue
            if key == "releases.count":
                if not isinstance(source.get("items"), list):
                    continue
                value, path = len(source["items"]), "/releases"
            else:
                value, path = source.get("tags_total"), "/tags"
        elif key == "ci.runs_seen":
            section = "ci"
            source = sections.get(section)
            if not isinstance(source, dict) or not isinstance(source.get("runs"), list):
                continue
            value, path = len(source["runs"]), SOURCE_PATH[section]
        elif key == "git.last_commit_at":
            section = "git"
            source = sections.get(section)
            if not isinstance(source, dict):
                continue
            value, path = source.get("last_commit_at"), SOURCE_PATH[section]
        elif key == "meta.description":
            section = "meta"
            source = sections.get(section)
            if not isinstance(source, dict) or "description" not in source:
                continue
            value, path = source["description"], SOURCE_PATH[section]
        else:
            continue
        if value is None:
            continue
        facts.append({"key": key, "title": key, "value": value,
                      "source": f"Данные на дату анализа · {SOURCE_LABEL[section]}",
                      "url": f"{base_url}{path.format(branch=branch)}",
                      "observed_at": snapshot.get("collected_at")})
    return facts
