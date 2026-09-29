"""SVG-бейдж Repo Health Score для README. Самодостаточный SVG без внешних ресурсов."""
from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

COLORS = {"good": "#2ea44f", "warn": "#dfb317", "bad": "#e05d44", "none": "#9f9f9f"}
CATEGORY_LABELS = {
    "security": "security", "code_health": "code health", "activity": "activity",
    "docs": "docs", "ci": "ci", "issues": "issues",
}


def color_for(score: float | None) -> str:
    if score is None:
        return COLORS["none"]
    return COLORS["good"] if score >= 70 else COLORS["warn"] if score >= 40 else COLORS["bad"]


def _width(text: str) -> int:
    """Приблизительная ширина строки для шрифта 11px Verdana."""
    narrow = sum(1 for ch in text if ch in "iljt.,:;'|! ")
    wide = sum(1 for ch in text if ch.isupper() or ch in "mwMW%")
    return int(6.2 * len(text) - 2.6 * narrow + 1.4 * wide) + 10


def render_badge(label: str, value: str, color: str, link: str | None = None) -> str:
    # Badge labels are public query input. Text and attribute values need
    # different XML escaping, otherwise quotes can create SVG attributes.
    label = "".join(ch for ch in label if ch in "\t\n\r" or ord(ch) >= 32)
    lw, vw = _width(label), _width(value)
    total = lw + vw
    title = f"{label}: {value}"
    body = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{total}" height="20" role="img" aria-label={quoteattr(title)}>
  <title>{escape(title)}</title>
  <linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/><stop offset="1" stop-opacity=".1"/></linearGradient>
  <clipPath id="r"><rect width="{total}" height="20" rx="3" fill="#fff"/></clipPath>
  <g clip-path="url(#r)">
    <rect width="{lw}" height="20" fill="#555"/>
    <rect x="{lw}" width="{vw}" height="20" fill="{color}"/>
    <rect width="{total}" height="20" fill="url(#s)"/>
  </g>
  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">
    <text x="{lw / 2:.0f}" y="15" fill="#010101" fill-opacity=".3">{escape(label)}</text>
    <text x="{lw / 2:.0f}" y="14">{escape(label)}</text>
    <text x="{lw + vw / 2:.0f}" y="15" fill="#010101" fill-opacity=".3">{escape(value)}</text>
    <text x="{lw + vw / 2:.0f}" y="14">{escape(value)}</text>
  </g>
</svg>'''
    if link:
        body = body.replace("<g clip-path=", f'<a xlink:href={quoteattr(link)} target="_blank"><g clip-path=', 1)
        body = body.replace("</svg>", "</a></svg>").replace("</g>\n</svg>", "</g></a></svg>")
    return body


def score_badge(score: float | None, label: str = "repo health", link: str | None = None) -> str:
    value = "нет данных" if score is None else f"{score:.0f}/100"
    return render_badge(label, value, color_for(score), link)


def category_badge(category: str, score: float | None, status: str, link: str | None = None) -> str:
    label = CATEGORY_LABELS.get(category, category)
    if status != "ok" or score is None:
        return render_badge(label, "no data", COLORS["none"], link)
    return render_badge(label, f"{score:.0f}", color_for(score), link)
