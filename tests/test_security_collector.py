from datetime import UTC, datetime
from types import SimpleNamespace

from repohealth.collectors.security import collect_security
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import PullRec, PullsStats, SecurityFinding, SecurityStats, SourceStatus
from repohealth.sourcecraft.client import AccessDenied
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
    assert "происхождение" in result.note


def test_upload_time_does_not_prove_scan_time():
    result = collect_security(_ctx({"source": "sarif", "uploaded_at": NOW.isoformat(), "findings": []}))
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert result.data.last_scan_at is None
    assert "дата сканирования" in result.note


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


def _appsec_ctx():
    ctx = _ctx({})
    ctx.extra["security_uploads"] = []
    ctx.extra["appsec_token"] = "test-token"
    ctx.meta = SimpleNamespace(id="repo-id", head_sha="current-sha")
    ctx.settings = SimpleNamespace(sc_appsec_base="https://appsec.sourcecraft.tech",
                                   sc_rate_limit_rps=8, sc_timeout_s=10, sc_max_retries=0)
    return ctx


def test_sourcecraft_appsec_findings_are_scored_without_persisting_code(monkeypatch):
    pages = [
        {"data": [{"status": 0, "severity": 3, "engineType": 3, "ruleName": "Unsafe input",
                   "fileName": "app.py", "startLine": 5, "latestTimeFound": 1_700_000_000_000,
                   "latestCommit": "current-sha", "codeBlock": "PRIVATE SOURCE CONTENT"}], "nextPageToken": "next"},
        {"data": [{"status": 0, "severity": 1, "engineType": 1, "ruleName": "Secret",
                   "fileName": "settings.py", "startLine": 2, "latestCommit": "current-sha"}], "nextPageToken": ""},
    ]

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, path, params):
            assert path == "/v1/defect-groups"
            assert params["gitRepo"] == "repo-id"
            assert params["status"] == "OPEN"
            assert params.get("pageToken") == ("next" if len(pages) == 1 else None)
            return pages.pop(0)

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    result = collect_security(_appsec_ctx())

    assert result.status == SourceStatus.PARTIAL
    assert result.data.open_by_severity == {"high": 1, "low": 1}
    assert result.data.open_secrets == 1
    assert result.data.last_scan_at is None
    assert "PRIVATE SOURCE CONTENT" not in result.data.model_dump_json()
    assert result.facts[0].url.endswith("/security/overview")


def test_historical_appsec_groups_are_excluded_from_current_findings(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *_args):
            return {"data": [
                {"status": 0, "severity": 2, "engineType": 3,
                 "latestCommit": "current-sha"},
                {"status": 0, "severity": 3, "engineType": 3,
                 "latestCommit": "old-sha"},
            ], "nextPageToken": ""}

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.PARTIAL
    assert result.data.open_by_severity == {"medium": 1}
    assert "исторических находок вне текущего коммита: 1" in result.note


def test_old_appsec_groups_do_not_lower_current_repository_score(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *_args):
            return {"data": [{"status": 0, "severity": 3, "engineType": 3,
                              "latestCommit": "old-sha"}], "nextPageToken": ""}

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert result.data.findings == []
    assert result.data.current_head_unverified is True
    assert result.data.prior_open_count == 1
    assert result.facts[0].key == "security.prior_open_count"
    assert "текущем коммите" in result.note


def test_empty_appsec_list_is_not_claimed_as_clean_scan(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *_args):
            return {"data": [], "nextPageToken": ""}

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert "не подтверждён" in result.note


def test_appsec_denied_does_not_score_security(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *_args):
            raise AccessDenied(403, "denied", "test", "/v1/defect-groups")

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.ACCESS_RESTRICTED
    assert result.data.findings == []
