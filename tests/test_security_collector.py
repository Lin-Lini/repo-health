from datetime import UTC, datetime
from types import SimpleNamespace

from repohealth.collectors.security import collect_security
from repohealth.snapshot.models import SourceStatus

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
