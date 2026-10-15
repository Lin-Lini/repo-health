"""Ключевые файлы репозитория: README, LICENSE, CONTRIBUTING, конфиги SourceCraft, манифесты.
Источник: git-клон (полный анализ) или RAW по sha (облегчённый). Содержимое не сохраняется — только признаки."""
from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import PurePosixPath

import yaml

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import FilesStats, ReadmeFeatures, SourceStatus
from repohealth.sourcecraft import git as gitmod
from repohealth.sourcecraft.raw import fetch_raw

README_NAMES = ["README.md", "README.MD", "readme.md", "README.rst", "README.txt", "README", "Readme.md", "README.ru.md"]
LICENSE_NAMES = ["LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "COPYING", "LICENSE-MIT", "LICENSE-APACHE"]
MANIFESTS = ["package.json", "pyproject.toml", "setup.py", "requirements.txt", "go.mod", "Cargo.toml", "pom.xml", "build.gradle",
             "build.gradle.kts", "composer.json", "Gemfile", "pubspec.yaml", "Package.swift", "CMakeLists.txt", "*.csproj"]
LOCKFILES = ["package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Pipfile.lock", "go.sum", "Cargo.lock",
             "composer.lock", "Gemfile.lock", "pubspec.lock", "requirements.lock", "npm-shrinkwrap.json", "bun.lock", "bun.lockb", "gradle.lockfile"]
LOCKS_FOR_MANIFEST = {
    "pyproject.toml": {"uv.lock", "poetry.lock", "Pipfile.lock", "requirements.lock"},
    "setup.py": {"uv.lock", "poetry.lock", "Pipfile.lock", "requirements.lock"},
    "requirements.txt": {"uv.lock", "poetry.lock", "Pipfile.lock", "requirements.lock"},
    "package.json": {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"},
    "composer.json": {"composer.lock"},
    "Gemfile": {"Gemfile.lock"},
    "pubspec.yaml": {"pubspec.lock"},
}
IGNORED_PROJECT_DIRS = {".git", ".venv", "venv", "node_modules", "vendor", "dist", "build", ".next", "fixtures", "testdata"}
RUN_FILES = ["Makefile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile", "Taskfile.yml", "justfile", "run.sh", "start.sh"]
LINTERS = {"ruff": [".ruff.toml", "ruff.toml"], "eslint": [".eslintrc", ".eslintrc.js", ".eslintrc.json", ".eslintrc.cjs", "eslint.config.js", "eslint.config.mjs"],
           "prettier": [".prettierrc", ".prettierrc.json", "prettier.config.js"], "flake8": [".flake8", "setup.cfg"], "golangci": [".golangci.yml", ".golangci.yaml"],
           "pre-commit": [".pre-commit-config.yaml"], "clippy": ["clippy.toml"], "ktlint": [".ktlint", "ktlint.gradle"]}
SPDX_PATTERNS = [
    ("MIT", re.compile(r"\bMIT License\b|Permission is hereby granted, free of charge", re.I)),
    ("Apache-2.0", re.compile(r"Apache License,?\s*Version 2\.0", re.I)),
    ("GPL-3.0", re.compile(r"GNU GENERAL PUBLIC LICENSE\s+Version 3", re.I)),
    ("GPL-2.0", re.compile(r"GNU GENERAL PUBLIC LICENSE\s+Version 2", re.I)),
    ("LGPL-3.0", re.compile(r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 3", re.I)),
    ("AGPL-3.0", re.compile(r"GNU AFFERO GENERAL PUBLIC LICENSE", re.I)),
    ("BSD-3-Clause", re.compile(r"Redistribution and use in source and binary forms.*neither the name", re.I | re.S)),
    ("BSD-2-Clause", re.compile(r"Redistribution and use in source and binary forms", re.I)),
    ("MPL-2.0", re.compile(r"Mozilla Public License,? v(ersion)?\s*2\.0", re.I)),
    ("Unlicense", re.compile(r"This is free and unencumbered software released into the public domain", re.I)),
    ("ISC", re.compile(r"\bISC License\b", re.I)),
]
SECTION_PATTERNS = {
    "install": re.compile(r"^#{1,4}\s*.*(install|установк|setup|getting started|начало работы|быстрый старт|quick ?start)", re.I | re.M),
    "run": re.compile(r"^#{1,4}\s*.*(run|запуск|запустить|start)", re.I | re.M),
    "usage": re.compile(r"^#{1,4}\s*.*(usage|использован|how to use|как пользоваться)", re.I | re.M),
    "build": re.compile(r"^#{1,4}\s*.*(build|сборк|compile|компил)", re.I | re.M),
    "test": re.compile(r"^#{1,4}\s*.*(test|тест)", re.I | re.M),
    "license": re.compile(r"^#{1,4}\s*.*(license|лицензи)", re.I | re.M),
    "contributing": re.compile(r"^#{1,4}\s*.*(contribut|вклад|участие)", re.I | re.M),
    "description": re.compile(r"^#{1,2}\s+\S", re.M),
}


def _readme_features(text: str) -> ReadmeFeatures:
    f = ReadmeFeatures(present=True, length=len(text), content_detection_version=2)
    f.headings = len(re.findall(r"^#{1,6}\s", text, re.M))
    f.sections = [name for name, pat in SECTION_PATTERNS.items() if pat.search(text)]
    # Ignore headings inside fenced examples and HTML comments. Preserve the
    # example's body as usage content, but do not let it create new sections.
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    cleaned = re.sub(r"(?m)^([^\n]+)\n(?:={3,}|-{3,})\s*$", r"# \1", cleaned)
    lines, fence = [], None
    for line in cleaned.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            lines.append("")
        else:
            lines.append("    " + line if fence else line)
    cleaned = "\n".join(lines)
    headings = list(re.finditer(r"^#{1,6}\s+[^\n]*", cleaned, re.M))
    f.content_sections = []
    intro = cleaned[:headings[0].start()] if headings else cleaned
    if re.search(r"[^\W_]", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", intro)):
        f.content_sections.append("description")
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(cleaned)
        body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cleaned[heading.end():end])
        if not re.search(r"[^\W_]", body):
            continue
        names = [name for name, pattern in SECTION_PATTERNS.items()
                 if name != "description" and pattern.search(heading.group())]
        f.content_sections.extend(names)
        if (index == 0 and heading.group().startswith("# ") and not names) or re.search(
            r"overview|about|description|обзор|описание|о проекте", heading.group(), re.I
        ):
            f.content_sections.append("description")
    f.content_sections = sorted(set(f.content_sections))
    f.has_badges = bool(re.search(r"!\[[^\]]*\]\([^)]*(badge|shields\.io|svg)", text, re.I))
    f.has_code_blocks = "```" in text
    if "run" not in f.sections and re.search(r"```(bash|sh|shell|console)?\s*\n\s*(docker|make|npm|pip|python|go run|cargo run|yarn|pnpm)", text, re.I):
        f.sections.append("run")
    return f


def _parse_ci_config(text: str) -> dict:
    try:
        cfg = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {"workflows": [], "triggers": [], "invalid": True}
    if not isinstance(cfg, dict):
        return {"workflows": [], "triggers": [], "invalid": True}
    workflows = [name for name, workflow in (cfg.get("workflows") or {}).items()
                 if isinstance(name, str) and isinstance(workflow, dict) and isinstance(workflow.get("tasks"), (list, dict)) and workflow["tasks"]
                 ] if isinstance(cfg.get("workflows"), dict) else []
    on_block = cfg.get("on") if "on" in cfg else cfg.get(True)  # PyYAML читает ключ on как булево True
    def referenced(value, depth=0):
        if depth > 8:  # YAML aliases can be recursive.
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            return [name for item in value for name in referenced(item, depth + 1)]
        if isinstance(value, dict):
            return referenced(value.get("workflows"), depth + 1)
        return []
    triggers = [event for event, value in on_block.items() if set(referenced(value)) & set(workflows)] if isinstance(on_block, dict) else []
    return {"workflows": workflows, "triggers": triggers, "invalid": not bool(workflows)}


def _dependency_files(paths: set[str]) -> tuple[list[str], list[str], list[str], list[str]]:
    """Найти реальные подпроекты и сопоставить lockfile с манифестом в той же папке."""
    project_paths = {p for p in paths if not (set(PurePosixPath(p).parts[:-1]) & IGNORED_PROJECT_DIRS)}
    manifests = sorted(p for p in project_paths if any(fnmatch(PurePosixPath(p).name, name) for name in MANIFESTS))
    locks = sorted(p for p in project_paths if PurePosixPath(p).name in LOCKFILES)
    lock_set = set(locks)
    required: list[str] = []
    unlocked: list[str] = []
    for manifest in manifests:
        path = PurePosixPath(manifest)
        candidates = LOCKS_FOR_MANIFEST.get(path.name)
        if not candidates:
            continue  # не у каждой экосистемы lockfile обязателен
        if path.name in {"setup.py", "requirements.txt"} and str(path.parent / "pyproject.toml") in project_paths:
            continue  # один Python-проект не учитывается несколько раз
        required.append(manifest)
        if not any(str(path.parent / name) in lock_set for name in candidates):
            unlocked.append(manifest)
    return manifests, locks, required, unlocked


def collect_files(ctx: Context) -> CollectorResult:
    paths: set[str] = ctx.extra.get("tree_paths") or set()
    if ctx.clone_path:
        reader: Callable[[str], bytes | None] = lambda p: gitmod.show_file(ctx.clone_path, p)  # noqa: E731
        paths = set(gitmod.list_files(ctx.clone_path))  # клон полон даже при усечённом API-дереве
        source_note = "git"
    elif ctx.meta.head_sha:
        sha = ctx.meta.head_sha
        reader = lambda p: fetch_raw(ctx.org, ctx.slug, sha, p, base=ctx.settings.sc_raw_base)  # noqa: E731
        source_note = "raw"
    else:
        return CollectorResult("files", SourceStatus.UNAVAILABLE, FilesStats(), error="нет ни клона, ни sha для RAW")
    if not paths:
        if ctx.extra.get("tree_status") in (SourceStatus.UNAVAILABLE, SourceStatus.ACCESS_RESTRICTED, SourceStatus.PARTIAL):
            return CollectorResult("files", SourceStatus.UNAVAILABLE, FilesStats(),
                                   error="дерево файлов недоступно; отсутствие файлов не подтверждено")
        return CollectorResult("files", SourceStatus.NOT_APPLICABLE, FilesStats(), note="нет файлов")

    unreadable: set[str] = set()

    def present(names: list[str]) -> str | None:
        for n in names:
            if n.endswith("*") or n.startswith("*"):
                pat = re.compile("^" + re.escape(n).replace("\\*", ".*") + "$")
                if any(pat.match(p) for p in paths):
                    return n
            elif n in paths:
                return n
        return None

    def read_text(name: str | None) -> str:
        if not name:
            return ""
        data = reader(name)
        if data is None:
            unreadable.add(name)
            return ""
        return data.decode("utf-8", errors="ignore")

    stats = FilesStats(inventory_complete=bool(ctx.clone_path) or not ctx.extra.get("tree_truncated", False))
    readme_name = present(README_NAMES)
    if readme_name:
        text = read_text(readme_name)
        stats.readme = _readme_features(text) if text.strip() else ReadmeFeatures(present=True, length=0, content_sections=[], content_detection_version=2)
        stats.readme_readable = readme_name not in unreadable
    license_name = present(LICENSE_NAMES)
    if license_name:
        stats.license_present = True
        text = read_text(license_name)[:20000]
        for spdx, pat in SPDX_PATTERNS:
            if pat.search(text):
                stats.license_spdx = spdx
                break
    stats.contributing = present(["CONTRIBUTING.md", "CONTRIBUTING", "CONTRIBUTING.rst", "docs/CONTRIBUTING.md", ".github/CONTRIBUTING.md"]) is not None
    stats.codeowners = present(["CODEOWNERS", ".sourcecraft/CODEOWNERS", "docs/CODEOWNERS", ".github/CODEOWNERS"]) is not None
    stats.changelog = present(["CHANGELOG.md", "CHANGELOG", "CHANGES.md", "HISTORY.md", "changelog.md"]) is not None
    stats.security_md = present(["SECURITY.md", ".github/SECURITY.md"]) is not None
    stats.review_config = ".sourcecraft/review.yaml" in paths
    stats.branch_policy = ".sourcecraft/branches.yaml" in paths
    stats.ci_config = ".sourcecraft/ci.yaml" in paths
    if stats.ci_config:
        ci_text = read_text(".sourcecraft/ci.yaml")
        ctx.extra["ci_config"] = None if ".sourcecraft/ci.yaml" in unreadable else _parse_ci_config(ci_text)
        stats.ci_config_valid = None if ctx.extra["ci_config"] is None else not ctx.extra["ci_config"]["invalid"]
    else:
        ctx.extra["ci_config"] = {} if stats.inventory_complete else None
        stats.ci_config_valid = False if stats.inventory_complete else None
    stats.dependency_manifests, stats.lockfiles, stats.lockfile_required_manifests, stats.unlocked_manifests = _dependency_files(paths)
    stats.run_instructions = present(RUN_FILES) is not None or "run" in stats.readme.sections or "install" in stats.readme.sections
    project_paths = {p for p in paths if not (set(PurePosixPath(p).parts[:-1]) & IGNORED_PROJECT_DIRS)}
    stats.linters = [name for name, files in LINTERS.items() if any(PurePosixPath(p).name in files for p in project_paths)]
    for pyproject in (p for p in project_paths if PurePosixPath(p).name == "pyproject.toml"):
        try:
            tooling = tomllib.loads(read_text(pyproject)).get("tool", {})
        except (tomllib.TOMLDecodeError, ValueError):
            continue
        for name in ("ruff", "black", "isort"):
            if name in tooling and name not in stats.linters:
                stats.linters.append(name)
    stats.editorconfig = any(PurePosixPath(p).name == ".editorconfig" for p in project_paths)
    stats.gitignore = ".gitignore" in paths
    if unreadable:
        stats.inventory_complete = False
    facts = [
        fact("files.readme", {"present": stats.readme.present, "length": stats.readme.length, "sections": stats.readme.sections, "content_sections": stats.readme.content_sections, "content_detection_version": stats.readme.content_detection_version}, "files",
             ctx.url(f"/-/blob/{ctx.meta.default_branch}/{readme_name}") if readme_name else ctx.url()),
        fact("files.license", {"present": stats.license_present, "spdx": stats.license_spdx}, "files", ctx.url()),
        fact("files.ci_config", stats.ci_config, "files",
             ctx.url(f"/-/blob/{ctx.meta.default_branch}/.sourcecraft/ci.yaml") if stats.ci_config else ctx.url()),
        fact("files.ci_config_valid", {"valid": stats.ci_config_valid, "triggers": (ctx.extra.get("ci_config") or {}).get("triggers", [])}, "files",
             ctx.url(f"/-/blob/{ctx.meta.default_branch}/.sourcecraft/ci.yaml")),
        fact("files.practices", {"contributing": stats.contributing, "codeowners": stats.codeowners, "changelog": stats.changelog, "security_md": stats.security_md, "review_config": stats.review_config, "branch_policy": stats.branch_policy}, "files", ctx.url()),
        fact("files.dependencies", {"manifests": stats.dependency_manifests, "lockfiles": stats.lockfiles, "unlocked": stats.unlocked_manifests}, "files", ctx.url()),
        fact("files.tooling", {"linters": stats.linters, "editorconfig": stats.editorconfig}, "files", ctx.url()),
    ]
    note = source_note if stats.inventory_complete else (
        "не удалось прочитать: " + ", ".join(sorted(unreadable)[:5]) if unreadable
        else "дерево файлов усечено: отсутствие файлов не подтверждено")
    return CollectorResult("files", SourceStatus.OK if stats.inventory_complete else SourceStatus.PARTIAL, stats,
                           completeness=1.0 if stats.inventory_complete else 0.7, note=note, facts=facts)
