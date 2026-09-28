"""Ключевые файлы репозитория: README, LICENSE, CONTRIBUTING, конфиги SourceCraft, манифесты.
Источник: git-клон (полный анализ) или RAW по sha (облегчённый). Содержимое не сохраняется — только признаки."""
from __future__ import annotations

import re
from collections.abc import Callable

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
             "composer.lock", "Gemfile.lock", "pubspec.lock", "requirements.lock"]
RUN_FILES = ["Makefile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile", "Taskfile.yml", "justfile", "run.sh", "start.sh"]
LINTERS = {"ruff": [".ruff.toml", "ruff.toml"], "eslint": [".eslintrc", ".eslintrc.js", ".eslintrc.json", ".eslintrc.cjs", "eslint.config.js", "eslint.config.mjs"],
           "prettier": [".prettierrc", ".prettierrc.json", "prettier.config.js"], "flake8": [".flake8", "setup.cfg"], "golangci": [".golangci.yml", ".golangci.yaml"],
           "pre-commit": [".pre-commit-config.yaml"], "editorconfig": [".editorconfig"], "clippy": ["clippy.toml"], "ktlint": [".ktlint", "ktlint.gradle"]}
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
    "run": re.compile(r"^#{1,4}\s*.*(run|запуск|usage|использован|how to use|как пользоваться)", re.I | re.M),
    "build": re.compile(r"^#{1,4}\s*.*(build|сборк|compile|компил)", re.I | re.M),
    "test": re.compile(r"^#{1,4}\s*.*(test|тест)", re.I | re.M),
    "license": re.compile(r"^#{1,4}\s*.*(license|лицензи)", re.I | re.M),
    "contributing": re.compile(r"^#{1,4}\s*.*(contribut|вклад|участие)", re.I | re.M),
    "description": re.compile(r"^#{1,2}\s+\S", re.M),
}


def _readme_features(text: str) -> ReadmeFeatures:
    f = ReadmeFeatures(present=True, length=len(text))
    f.headings = len(re.findall(r"^#{1,6}\s", text, re.M))
    f.sections = [name for name, pat in SECTION_PATTERNS.items() if pat.search(text)]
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
    workflows = list((cfg.get("workflows") or {}).keys()) if isinstance(cfg.get("workflows"), dict) else []
    on_block = cfg.get("on") if "on" in cfg else cfg.get(True)  # PyYAML читает ключ on как булево True
    triggers = list(on_block.keys()) if isinstance(on_block, dict) else []
    return {"workflows": workflows, "triggers": triggers, "invalid": False}


def collect_files(ctx: Context) -> CollectorResult:
    paths: set[str] = ctx.extra.get("tree_paths") or set()
    if ctx.clone_path:
        reader: Callable[[str], bytes | None] = lambda p: gitmod.show_file(ctx.clone_path, p)  # noqa: E731
        if not paths:
            paths = set(gitmod.list_files(ctx.clone_path))
        source_note = "git"
    elif ctx.meta.head_sha:
        sha = ctx.meta.head_sha
        reader = lambda p: fetch_raw(ctx.org, ctx.slug, sha, p, base=ctx.settings.sc_raw_base)  # noqa: E731
        source_note = "raw"
    else:
        return CollectorResult("files", SourceStatus.UNAVAILABLE, FilesStats(), error="нет ни клона, ни sha для RAW")
    if not paths:
        return CollectorResult("files", SourceStatus.NOT_APPLICABLE, FilesStats(), note="нет файлов")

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
        return data.decode("utf-8", errors="ignore") if data else ""

    stats = FilesStats()
    readme_name = present(README_NAMES)
    if readme_name:
        text = read_text(readme_name)
        stats.readme = _readme_features(text) if text.strip() else ReadmeFeatures(present=True, length=0)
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
        ctx.extra["ci_config"] = _parse_ci_config(read_text(".sourcecraft/ci.yaml"))
    else:
        ctx.extra["ci_config"] = {}
    stats.dependency_manifests = [m for m in MANIFESTS if present([m])]
    stats.lockfiles = [m for m in LOCKFILES if present([m])]
    stats.run_instructions = present(RUN_FILES) is not None or "run" in stats.readme.sections or "install" in stats.readme.sections
    stats.linters = [name for name, files in LINTERS.items() if present(files)]
    stats.editorconfig = ".editorconfig" in paths
    stats.gitignore = ".gitignore" in paths
    facts = [
        fact("files.readme", {"present": stats.readme.present, "length": stats.readme.length, "sections": stats.readme.sections}, "files", ctx.url(f"/-/blob/{ctx.meta.default_branch}/{readme_name or 'README.md'}")),
        fact("files.license", {"present": stats.license_present, "spdx": stats.license_spdx}, "files", ctx.url()),
        fact("files.ci_config", stats.ci_config, "files", ctx.url(f"/-/blob/{ctx.meta.default_branch}/.sourcecraft/ci.yaml")),
        fact("files.practices", {"contributing": stats.contributing, "codeowners": stats.codeowners, "changelog": stats.changelog, "review_config": stats.review_config, "branch_policy": stats.branch_policy}, "files", ctx.url()),
    ]
    return CollectorResult("files", SourceStatus.OK, stats, note=source_note, facts=facts)
