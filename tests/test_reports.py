"""Рендеринг отчётов без базы: из снапшота и результата расчёта."""
import os
import re
from datetime import date
from types import SimpleNamespace

import pytest

from repohealth.methodology.engine import score_snapshot
from repohealth.reports.render import render_html, render_markdown
from repohealth.reports.store import get_or_build
from repohealth.snapshot.models import SecurityFinding, SecurityStats
from repohealth.views import history_impact, verdict, view_from_score
from tests.scenarios.factory import NOW, healthy, na


@pytest.fixture
def view():
    snap = healthy()
    snap.files.license_present, snap.files.license_spdx = False, None  # чтобы появились рекомендации
    snap.security = SecurityStats(source="sourcecraft_appsec", scanning_enabled=True,
                                  verified_commit_sha=snap.meta.head_sha, open_findings_complete=True,
                                  findings=[SecurityFinding(severity="critical", kind="sca", status="open")], last_scan_at=NOW)
    return view_from_score(snap, score_snapshot(snap, now=NOW))


def test_markdown_has_required_sections(view):
    md = render_markdown(view)
    for section in ["# Repo Health:", "## Оценки по категориям", "## Рекомендации", "## Подтверждающие факты", "## Сбор данных", "Как получен итог"]:
        assert section in md, section
    assert f"{view['score']['total']} / 100" in md
    assert view["repository"]["web_url"] in md


def test_report_uses_correct_reaction_plural(view):
    view["repository"]["likes"] = 1
    assert "1 реакция" in render_markdown(view)
    assert "1 реакция" in render_html(view)


def test_markdown_tables_are_well_formed(view):
    md = render_markdown(view)
    lines = md.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("|") and set(line.replace("|", "").strip()) <= {"-", " "}:
            assert lines[i - 1].startswith("|"), f"заголовок таблицы оторван в строке {i}"
            assert lines[i - 2].strip() == "", f"перед таблицей нет пустой строки (строка {i})"


def test_markdown_recommendations_are_separated(view):
    md = render_markdown(view)
    headers = re.findall(r"^### \d+\. ", md, re.M)
    assert len(headers) == len(view["recommendations"]) > 0


def test_no_data_block_explains_reason(view):
    snap = healthy()
    snap.issues = None
    snap.coverage["issues"] = na("нет issues")
    v = view_from_score(snap, score_snapshot(snap, now=NOW))
    md = render_markdown(v)
    assert "## Нет данных" in md and "Нет данных" in md
    assert "не подменялись нулями" in md


def test_html_renders_and_marks_no_data(view):
    snap = healthy()
    snap.security = None
    snap.coverage["security"] = na("сканирование выключено")
    v = view_from_score(snap, score_snapshot(snap, now=NOW))
    html = render_html(v)
    assert html.startswith("<!doctype html>") and "</html>" in html
    assert 'class="cat nodata"' in html  # категория без данных визуально отличается
    assert "Нет данных" in html


def test_html_report_escapes_repository_content(view):
    payload = '<img src=x onerror="alert(1)">'
    view["repository"]["description"] = payload
    html = render_html(view)
    assert payload not in html
    assert '&lt;img src=x onerror=&#34;alert(1)&#34;&gt;' in html
    assert payload in render_markdown(view)


def test_empty_repository_report_does_not_crash():
    snap = healthy()
    snap.meta.is_empty = True
    v = view_from_score(snap, score_snapshot(snap, now=NOW))
    md = render_markdown(v)
    assert "не рассчитан" in md
    assert render_html(v)


def test_history_impact_highlights_total_and_top_categories():
    impact = history_impact([
        {"day": date(2026, 1, 1), "total": 28.8, "rank": None,
         "categories": {"docs": 20.0, "ci": 10.0, "security": 50.0}},
        {"day": date(2026, 1, 2), "total": 82.0, "rank": None,
         "categories": {"docs": 92.0, "ci": 85.0, "security": 70.0}},
    ])
    assert impact == {
        "from": date(2026, 1, 1),
        "to": date(2026, 1, 2),
        "before": 28.8,
        "after": 82.0,
        "delta": 53.2,
        "category_deltas": [
            {"id": "ci", "before": 10.0, "after": 85.0, "delta": 75.0},
            {"id": "docs", "before": 20.0, "after": 92.0, "delta": 72.0},
            {"id": "security", "before": 50.0, "after": 70.0, "delta": 20.0},
        ],
    }


def test_history_impact_ignores_methodology_change():
    old = {"day": date(2026, 1, 1), "total": 85.0, "categories": {"ci": None},
           "methodology_version": "1.1"}
    new = {"day": date(2026, 1, 2), "total": 68.0, "categories": {"ci": 0.0},
           "methodology_version": "1.2"}
    assert history_impact([old, new]) is None
    later = {"day": date(2026, 1, 3), "total": 76.0, "categories": {"ci": 60.0},
             "methodology_version": "1.2"}
    assert history_impact([old, new, later])["delta"] == 8.0


def test_reports_include_history_impact(view):
    view["history"] = [
        {"day": date(2026, 1, 1), "total": 28.8, "rank": None, "categories": {"docs": 20.0}},
        {"day": date(2026, 1, 2), "total": 82.0, "rank": 1, "categories": {"docs": 92.0}},
    ]
    view["impact"] = history_impact(view["history"])
    md = render_markdown(view)
    html = render_html(view)
    assert "## Изменение за период" in md
    assert "28.8 → 82.0" in md
    assert "**Документация:** 20.0 → 92.0" in md
    assert 'class="impact"' in html
    assert "28.8 → 82.0" in html
    assert '<span class="good">(+53.2)</span>' in html


def test_report_cache_rebuilds_when_template_is_newer(view, tmp_path, monkeypatch):
    import repohealth.reports.store as store

    monkeypatch.setattr(store, "get_settings", lambda: SimpleNamespace(workdir=str(tmp_path)))
    data, path = get_or_build(view, "html")
    assert data and path.exists()
    path.write_text("stale", encoding="utf-8")
    os.utime(path, (1, 1))

    rebuilt, same_path = get_or_build(view, "html")

    assert same_path == path
    assert rebuilt != b"stale"
    assert b"Repo Health" in rebuilt


def test_verdict_qualifies_high_score_with_low_confidence():
    assert verdict(86.1, [], 0.56).startswith("Высокий Score, но")
    assert "недостаточно" in verdict(86.1, [], 0.56)
    assert verdict(86.1, [], 0.6) == "Отличное состояние"
    assert verdict(None, [], 0.2) == "Недостаточно данных для оценки"


def test_report_explains_confirmed_absence_of_ci():
    snap = healthy()
    snap.files.ci_config = False
    snap.ci.config_present = False
    snap.ci.runs = []
    snap.ci.pr_workflow_statuses = []
    view = view_from_score(snap, score_snapshot(snap, now=NOW))
    md = render_markdown(view)
    assert "Диапазон по доступным доказательствам" in md
    assert "не статистический доверительный интервал" in md
    assert "Диапазон доказательств" in render_html(view)
