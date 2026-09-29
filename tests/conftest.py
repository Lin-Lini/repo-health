"""Keep local service credentials out of unit tests and network calls."""
from __future__ import annotations

import pytest

from repohealth.config import get_settings


@pytest.fixture(autouse=True)
def isolate_service_credentials(monkeypatch):
    monkeypatch.setenv("SOURCECRAFT_API_TOKEN", "")
    monkeypatch.setenv("SOURCECRAFT_PAT", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
