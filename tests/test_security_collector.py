from datetime import UTC, datetime
from types import SimpleNamespace

from repohealth.collectors.security import collect_security
from repohealth.methodology.engine import score_snapshot
from repohealth.snapshot.models import PullRec, PullsStats, SecurityFinding, SecurityStats, SourceStatus
from repohealth.sourcecraft.client import AccessDenied
from tests.scenarios.factory import healthy

NOW = datetime(2026, 9, 28, tzinfo=UTC)
SCAN_TIME = int(NOW.timestamp() * 1000)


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


def _fake_appsec(monkeypatch, *, groups=None, scan_status="FINISHED", scan_sha="current-sha", error=None):
    groups = groups if groups is not None else []
    requests = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, path, params):
            requests.append((path, params))
            if error:
                raise error
            assert params["gitRepo"] == "repo-id"
            if path == "/v1/scans/latest":
                return {"uuid": "scan-uuid", "status": 2}
            if path == "/v1/scans/scan-uuid":
                return {"uuid": "scan-uuid", "status": scan_status, "commitHash": scan_sha,
                        "timeFinished": SCAN_TIME}
            assert path == "/v1/defect-groups"
            assert params["scanUuid"] == "scan-uuid"
            assert params["status"] == ["OPEN", "TRIAGE_IN_PROGRESS", "TRIAGED_TP", "FIX_IN_PROGRESS"]
            rows = groups
            if "severity" in params:
                rows = [r for r in rows if r["filter_severity"] == params["severity"]]
            if "type" in params:
                rows = [r for r in rows if r.get("filter_type") == params["type"]]
            rows = [{k: v for k, v in r.items() if k not in ("filter_severity", "filter_type")} for r in rows]
            return {"data": rows, "nextPageToken": "", "totalSize": len(rows)}

    monkeypatch.setattr("repohealth.collectors.security.SourceCraftClient", FakeClient)
    return requests


def test_current_finished_clean_appsec_scan_is_scored(monkeypatch):
    requests = _fake_appsec(monkeypatch)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.OK
    assert result.data.scanning_enabled is True
    assert result.data.last_scan_at == NOW
    assert result.data.open_by_severity == {}
    assert [path for path, _ in requests] == ["/v1/scans/latest", "/v1/scans/scan-uuid", "/v1/defect-groups"]


def test_verified_clean_appsec_scan_is_not_replaced_by_upload_or_pr_comments(monkeypatch):
    _fake_appsec(monkeypatch)
    ctx = _appsec_ctx()
    ctx.extra["security_uploads"] = [{
        "source": "sarif", "uploaded_at": NOW.isoformat(), "last_scan_at": NOW.isoformat(),
        "findings": [{"severity": "critical", "status": "open"}],
    }]
    ctx.extra["pulls_stats"] = PullsStats(items=[PullRec(
        slug="1", status="merged", created_at=NOW, appsec_comments=3,
    )])
    result = collect_security(ctx)
    assert result.status == SourceStatus.OK
    assert result.data.source == "sourcecraft_appsec"
    assert result.data.findings == []
    assert "открытых групп: 0" in result.note


def test_current_findings_use_named_filters_instead_of_numeric_enum_guesses(monkeypatch):
    groups = [
        {"uuid": "high", "status": 7, "severity": 17, "engineType": 29,
         "filter_severity": "HIGH", "filter_type": "SAST", "ruleName": "Unsafe input", "fileName": "app.py",
         "startLine": 5, "latestTimeFound": SCAN_TIME, "codeBlock": "PRIVATE SOURCE CONTENT"},
        {"uuid": "secret", "status": 99, "severity": 42, "engineType": 123,
         "filter_severity": "CRITICAL", "filter_type": "SECRETS", "ruleName": "Secret"},
    ]
    requests = _fake_appsec(monkeypatch, groups=groups)
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.OK  # complete current findings; resolved history is not a scored metric
    assert result.data.open_by_severity == {"high": 1, "critical": 1}
    assert result.data.open_secrets == 1
    assert {f.kind for f in result.data.findings} == {"sast", "secret"}
    assert result.data.last_scan_at == NOW
    assert next(f for f in result.data.findings if f.title == "Unsafe input").detected_at == NOW
    assert "PRIVATE SOURCE CONTENT" not in result.data.model_dump_json()
    assert result.facts[0].url.endswith("/security/overview")
    assert {params.get("severity") for path, params in requests if path == "/v1/defect-groups"} == {
        None, "LOW", "MEDIUM", "HIGH", "CRITICAL",
    }


def test_scan_from_another_commit_is_not_counted(monkeypatch):
    requests = _fake_appsec(monkeypatch, scan_sha="old-sha")
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert result.data.findings == []
    assert result.data.current_head_unverified is True
    assert "другому коммиту" in result.note
    assert len(requests) == 2


def test_unfinished_scan_does_not_prove_clean_security(monkeypatch):
    _fake_appsec(monkeypatch, scan_status="FAILED")
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.NOT_APPLICABLE
    assert "не завершено" in result.note


def test_appsec_denied_does_not_score_security(monkeypatch):
    _fake_appsec(monkeypatch, error=AccessDenied(403, "denied", "test", "/v1/scans/latest"))
    result = collect_security(_appsec_ctx())
    assert result.status == SourceStatus.ACCESS_RESTRICTED
    assert result.data.findings == []
