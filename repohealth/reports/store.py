"""Файловое хранилище готовых отчётов: путь зависит от score_id, поэтому кэш не устаревает."""
from __future__ import annotations

from pathlib import Path

from repohealth.config import get_settings

EXT = {"md": "md", "html": "html", "pdf": "pdf"}


def _sources_mtime() -> float:
    template_dir = Path(__file__).with_name("templates")
    sources = [Path(__file__).with_name("render.py"), Path(__file__).parent.parent / "views.py",
               *template_dir.glob("*.j2")]
    return max(p.stat().st_mtime for p in sources)


def report_path(repo_full: str, score_id: str, fmt: str) -> Path:
    base = Path(get_settings().workdir) / "reports" / repo_full.replace("/", "__")
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{score_id}.{EXT[fmt]}"


def get_or_build(view: dict, fmt: str) -> tuple[bytes, Path]:
    from repohealth.reports.render import render_html, render_markdown, render_pdf

    score = view.get("score") or {}
    key = score.get("id") or "no-score"
    path = report_path(view["repository"]["full_name"], key, fmt)
    if path.exists() and path.stat().st_size > 0 and path.stat().st_mtime >= _sources_mtime():
        return path.read_bytes(), path
    if fmt == "md":
        data = render_markdown(view).encode()
    elif fmt == "html":
        data = render_html(view).encode()
    else:
        data = render_pdf(view)
    path.write_bytes(data)
    return data, path
