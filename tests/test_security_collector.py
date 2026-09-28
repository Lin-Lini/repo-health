from datetime import UTC, datetime
from types import SimpleNamespace

from repohealth.collectors.security import collect_security
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import PullRec, PullsStats, SecurityFinding, SecurityStats, SourceStatus
from tests.scenarios.factory import healthy

NOW = datetime(2026, 9, 28, tzinfo=UTC)


def _ctx(upload: dict):
    return SimpleNamespace(
        extra={"security_uploads": [upload], "pulls_stats": None},
        url=lambda suffix="": f"https://sourcecraft.dev/org/repo{suffix}",
    )


def test_empty_sarif_upload_is_clean_security_scan():
    result = collect_security(_ctx({"source": "sarif", "uploaded_at": NOW.isoformat(), "last_scan_at": NOW.isoformat(), "findings": []}))

    assert result.status == SourceStatus.OK
    assert result.data.scanning_enabled is True
    assert result.data.open_by_severity == {}
    assert result.facts[0].key == "security.open_by_severity"


def test_sbom_without_vulnerabilities_is_not_appsec_scan():
    result = collect_security(_ctx({"source": "sbom", "uploaded_at": NOW.isoformat(), "packages": 12, "findings": []}))

    assert result.status == SourceStatus.NOT_APPLICABLE
    assert "SBOM" in result.note


def test_pr_comment_counts_are_observation_not_security_findings():
    ctx = _ctx({})
    ctx.extra["security_uploads"] = []
    ctx.extra["pulls_stats"] = PullsStats(items=[PullRec(
        slug="1", status="merged", created_at=NOW, appsec_comments=3,
    )])
    result = collect_security(ctx)
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert result.data.findings == []
    assert result.facts[0].value == 3
    assert "не входят в Security Score" in result.note


def test_legacy_pr_comment_snapshot_is_not_scored_as_appsec():
    snap = healthy()
    snap.security = SecurityStats(source="pr_comments", findings=[
        SecurityFinding(severity="unknown", status="resolved"),
    ])
    score = score_snapshot(snap, now=NOW)
    assert score.categories["security"].status == "no_data"
    assert "комментарии AppSec" in score.categories["security"].reason
