"""Состояние кода: TODO/FIXME, объём по языкам, тесты, крупные и бинарные файлы. Читает архив HEAD потоком, ничего не сохраняет."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.collectors.test_signals import SUPPORTED, has_test_definition
from repohealth.snapshot.models import CodeStats, SourceStatus
from repohealth.sourcecraft import git as gitmod

SKIP_DIRS = re.compile(r"(^|/)(node_modules|vendor|dist|build|target|\.git|__pycache__|\.venv|venv|third_party|3rdparty|\.idea|coverage|\.next|out|bin|obj|Pods)(/|$)")
TEST_PATH = re.compile(r"(^|/)(tests?|spec|__tests__|e2e)(/|$)|_test\.[a-z]+$|\.test\.[a-z]+$|\.spec\.[a-z]+$|(^|/)test_[^/]+\.py$", re.I)
TODO_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX|BUG)\b[:\s(]", re.I)
LANG_BY_EXT = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".java": "Java",
    ".kt": "Kotlin", ".kts": "Kotlin", ".rs": "Rust", ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".cs": "C#",
    ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".dart": "Dart", ".scala": "Scala", ".sh": "Shell", ".bash": "Shell", ".lua": "Lua",
    ".html": "HTML", ".css": "CSS", ".scss": "SCSS", ".vue": "Vue", ".sql": "SQL", ".m": "Objective-C", ".r": "R", ".jl": "Julia", ".ex": "Elixir",
    ".hs": "Haskell", ".bsl": "1C", ".os": "OneScript", ".ipynb": "Jupyter", ".yml": "YAML", ".yaml": "YAML", ".json": "JSON", ".md": "Markdown", ".toml": "TOML",
}
CODE_LANGS = {"Python", "JavaScript", "TypeScript", "Go", "Java", "Kotlin", "Rust", "C", "C++", "C#", "Ruby", "PHP", "Swift", "Dart", "Scala", "Shell", "Lua", "Vue", "SQL", "Objective-C", "R", "Julia", "Elixir", "Haskell", "1C", "OneScript", "HTML", "CSS", "SCSS"}


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data[:4096]


def collect_code(ctx: Context) -> CollectorResult:
    if not ctx.clone_path:
        return CollectorResult("code", SourceStatus.UNAVAILABLE, CodeStats(), error="клон не выполнен")
    s = ctx.settings
    stats = CodeStats(test_content_checked=True, test_definition_files=0, test_detection_complete=True)
    lines_by_lang: Counter[str] = Counter()
    todo_by_kind: Counter[str] = Counter()
    todo_lines: dict[str, list[int]] = defaultdict(list)
    scanned = 0
    for f in gitmod.iter_archive(ctx.clone_path, max_file_bytes=s.cap_code_file_bytes):
        if SKIP_DIRS.search(f.path):
            continue
        if f.data is None:
            stats.truncated = True
            stats.files_skipped_large += 1
            stats.large_files += 1
            continue
        scanned += 1
        if scanned > s.cap_code_files:
            stats.truncated = True
            break
        if _is_binary(f.data):
            stats.binary_files += 1
            continue
        ext = "." + f.path.rsplit(".", 1)[-1].lower() if "." in f.path.rsplit("/", 1)[-1] else ""
        lang = LANG_BY_EXT.get(ext)
        text = f.data.decode("utf-8", errors="ignore")
        n_lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        is_test = bool(TEST_PATH.search(f.path))
        if lang in CODE_LANGS:
            lines_by_lang[lang] += n_lines
            stats.code_lines += n_lines
            if lang not in SUPPORTED:
                stats.test_detection_complete = False
            if is_test or lang == "Rust":
                detected = has_test_definition(text, lang)
                if detected is None:
                    stats.test_detection_complete = False
                elif detected:
                    stats.test_definition_files += 1
            if is_test:
                stats.test_files += 1
                stats.nonempty_test_files += int(bool(text.strip()))
                stats.test_lines += n_lines
            for i, line in enumerate(text.splitlines(), 1):
                m = TODO_RE.search(line)
                if m:
                    kind = m.group(1).upper()
                    todo_by_kind[kind] += 1
                    stats.todo_total += 1
                    if len(todo_lines[f.path]) < 50:
                        todo_lines[f.path].append(i)
                    if len(stats.todo_examples) < 20:
                        stats.todo_examples.append({"path": f.path, "line": i, "text": line.strip()[:120]})
    stats.files_scanned = scanned
    stats.lines_by_language = dict(lines_by_lang.most_common(12))
    stats.todo_by_kind = dict(todo_by_kind)
    stats.todo_files = len(todo_lines)
    # Возраст TODO по blame — ограниченная выборка (кап по строкам), чтобы не тормозить крупные репо
    if stats.todo_total:
        budget = s.cap_todo_blame_lines
        old = blamed = 0
        cutoff = datetime.now() - timedelta(days=180)
        for path, lines in sorted(todo_lines.items(), key=lambda kv: -len(kv[1])):
            if budget <= 0:
                break
            take = lines[: min(len(lines), budget)]
            dates = gitmod.blame_line_dates(ctx.clone_path, path, take)
            budget -= len(take)
            for ln in take:
                d = dates.get(ln)
                if d is None:
                    continue
                blamed += 1
                if d < cutoff:
                    old += 1
        stats.todo_blamed = blamed
        stats.todo_old_180d = old if blamed else None
    facts = [
        fact("code.todo_total", stats.todo_total, "code", ctx.url()),
        fact("code.todo_old_180d", stats.todo_old_180d, "code", ctx.url()),
        fact("code.test_files", stats.test_files, "code", ctx.url()),
        fact("code.test_definition_files", stats.test_definition_files, "code", ctx.url()),
        fact("code.nonempty_test_files", stats.nonempty_test_files, "code", ctx.url()),
        fact("code.lines", stats.code_lines, "code", ctx.url()),
    ]
    status = SourceStatus.PARTIAL if stats.truncated else SourceStatus.OK
    return CollectorResult("code", status, stats, completeness=0.7 if stats.truncated else 1.0, facts=facts,
                           note=f"просканировано {scanned} файлов" + (" (усечено)" if stats.truncated else ""))
