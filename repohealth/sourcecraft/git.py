"""Работа с git: bare-клон одной ветки (полный или shallow), разбор истории, выгрузка файлов.

Сервер git.sourcecraft.dev не поддерживает partial clone (--filter игнорируется), но поддерживает shallow.
TLS-соединения обрываются, поэтому клон выполняется с повторами. Клон живёт во временной папке и удаляется.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from repohealth.logging import get_logger

log = get_logger(__name__)

BOT_PATTERNS = re.compile(r"(^robot-|-bot$|\[bot\]|^dependabot|^renovate|^ci@|github-actions|\brobot\b|\bbot\b)", re.I)
# noreply-адреса GitHub принадлежат людям (импортированные репозитории), ботами не считаются


@dataclass
class Commit:
    sha: str
    author_name: str
    author_email: str
    authored_at: datetime
    parents: list[str]
    subject: str
    files_changed: int = 0
    additions: int = 0
    deletions: int = 0

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def is_bot(self) -> bool:
        return bool(BOT_PATTERNS.search(self.author_email) or BOT_PATTERNS.search(self.author_name))

    @property
    def author_key(self) -> str:
        return self.author_email.lower() or self.author_name.lower()


@dataclass
class CloneResult:
    path: Path
    shallow: bool
    seconds: float
    size_bytes: int
    head_sha: str
    branch: str


class GitError(Exception):
    pass


def _run(args: list[str], cwd: Path | None = None, timeout: int = 600, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip()[:500])
    return proc.stdout


def _repo_digest(org: str, slug: str) -> str:
    return hashlib.sha256(f"{org}/{slug}".encode()).hexdigest()[:12]


def _clone_prefix(org: str, slug: str) -> str:
    return f"repo__{_repo_digest(org, slug)}__"


def _auth_prefix(org: str, slug: str) -> str:
    digest = hashlib.sha256(f"{org}/{slug}".encode()).hexdigest()[:12]
    return f"auth__{digest}__"


def _write_askpass(dst: Path) -> Path:
    script = dst / ".git-askpass.sh"
    script.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "*Username*) printf '%s\\n' x-token ;;\n"
        "*Password*) printf '%s\\n' \"$SOURCECRAFT_GIT_TOKEN\" ;;\n"
        "*) printf '\\n' ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    script.chmod(0o700)
    return script


def clone_bare(org: str, slug: str, branch: str, token: str, workdir: Path, host: str = "git.sourcecraft.dev",
               shallow_since: str | None = None, timeout: int = 600, retries: int = 5) -> CloneResult:
    """Bare-клон одной ветки. shallow_since='2.years' даёт усечённую историю для крупных репозиториев."""
    workdir.mkdir(parents=True, exist_ok=True)
    dst = Path(tempfile.mkdtemp(prefix=_clone_prefix(org, slug), dir=workdir))
    auth_dir = Path(tempfile.mkdtemp(prefix=_auth_prefix(org, slug), dir=workdir))
    auth_env = {"SOURCECRAFT_GIT_TOKEN": token}
    url = f"https://{host}/{org}/{slug}.git"
    args = ["git", "clone", "--bare", "--single-branch", "--branch", branch, "--quiet"]
    if shallow_since:
        args.append(f"--shallow-since={shallow_since}")
    last = ""
    t0 = time.monotonic()
    for attempt in range(retries):
        shutil.rmtree(dst, ignore_errors=True)
        shutil.rmtree(auth_dir, ignore_errors=True)
        dst.mkdir(parents=True, exist_ok=True)
        auth_dir.mkdir(parents=True, exist_ok=True)
        askpass = _write_askpass(auth_dir)
        auth_env["GIT_ASKPASS"] = str(askpass)
        try:
            _run([*args, url, str(dst)], timeout=timeout, env=auth_env)
            head = _run(["git", "rev-parse", "HEAD"], cwd=dst).strip()
            size = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file())
            shutil.rmtree(auth_dir, ignore_errors=True)
            return CloneResult(dst, bool(shallow_since), time.monotonic() - t0, size, head, branch)
        except (GitError, subprocess.TimeoutExpired) as exc:
            last = str(exc).replace(token, "***")
            log.warning("git.clone.retry", repo=f"{org}/{slug}", attempt=attempt + 1, error=last[:160])
            time.sleep(min(20, 2**attempt))
    shutil.rmtree(dst, ignore_errors=True)
    shutil.rmtree(auth_dir, ignore_errors=True)
    raise GitError(f"clone failed after {retries} attempts: {last}")


def cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


_LOG_FORMAT = "%H%x1f%an%x1f%ae%x1f%aI%x1f%P%x1f%s"


def iter_commits(repo: Path, since: str | None = None, max_count: int | None = None) -> Iterator[Commit]:
    """git log с numstat: коммиты HEAD с числом изменённых файлов и строк."""
    args = ["git", "log", f"--format=%x1e{_LOG_FORMAT}", "--numstat", "--no-color", "HEAD"]
    if since:
        args.append(f"--since={since}")
    if max_count:
        args.append(f"--max-count={max_count}")
    out = _run(args, cwd=repo, timeout=600)
    for block in out.split("\x1e"):
        block = block.strip("\n")
        if not block:
            continue
        head, _, rest = block.partition("\n")
        parts = head.split("\x1f")
        if len(parts) < 6:
            continue
        sha, an, ae, date, parents, subject = parts[:6]
        try:
            authored = datetime.fromisoformat(date)
        except ValueError:
            continue
        c = Commit(sha, an, ae, authored, parents.split() if parents else [], subject)
        for line in rest.splitlines():
            cols = line.split("\t")
            if len(cols) == 3:
                c.files_changed += 1
                c.additions += int(cols[0]) if cols[0].isdigit() else 0
                c.deletions += int(cols[1]) if cols[1].isdigit() else 0
        yield c


def commit_count(repo: Path) -> int:
    return int(_run(["git", "rev-list", "--count", "HEAD"], cwd=repo).strip() or 0)


def is_shallow(repo: Path) -> bool:
    return (repo / "shallow").exists()


def show_file(repo: Path, path: str, max_bytes: int = 512_000) -> bytes | None:
    proc = subprocess.run(["git", "show", f"HEAD:{path}"], cwd=repo, capture_output=True, timeout=60)
    if proc.returncode != 0:
        return None
    return proc.stdout[:max_bytes]


def list_files(repo: Path) -> list[str]:
    return [line for line in _run(["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=repo, timeout=300).splitlines() if line]


@dataclass
class ArchiveFile:
    path: str
    size: int
    data: bytes | None  # None если файл пропущен по размеру


def iter_archive(repo: Path, max_file_bytes: int = 1_000_000) -> Iterator[ArchiveFile]:
    """Потоково читает содержимое HEAD через git archive, не распаковывая на диск."""
    proc = subprocess.Popen(["git", "archive", "--format=tar", "HEAD"], cwd=repo, stdout=subprocess.PIPE)
    assert proc.stdout is not None
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                if not member.isfile():
                    continue
                if member.size > max_file_bytes:
                    yield ArchiveFile(member.name, member.size, None)
                    continue
                f = tar.extractfile(member)
                yield ArchiveFile(member.name, member.size, f.read() if f else b"")
    finally:
        proc.stdout.close()
        proc.wait(timeout=60)


def blame_line_dates(repo: Path, path: str, lines: list[int], timeout: int = 60) -> dict[int, datetime]:
    """Даты авторства заданных строк файла (для возраста TODO). Ограничить число строк снаружи."""
    if not lines:
        return {}
    args = ["git", "blame", "--line-porcelain"]
    for ln in lines:
        args += ["-L", f"{ln},{ln}"]
    args += ["HEAD", "--", path]
    try:
        out = _run(args, cwd=repo, timeout=timeout)
    except (GitError, subprocess.TimeoutExpired):
        return {}
    result: dict[int, datetime] = {}
    current_line: int | None = None
    for line in out.splitlines():
        if re.match(r"^[0-9a-f]{40} \d+ (\d+)", line):
            current_line = int(line.split()[2])
        elif line.startswith("author-time ") and current_line is not None:
            result[current_line] = datetime.fromtimestamp(int(line.split()[1]))
    return result
