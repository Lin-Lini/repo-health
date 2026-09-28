from __future__ import annotations

import stat


def test_missing_runtime_secrets_are_persisted_in_workdir(tmp_path, monkeypatch):
    from repohealth.config import get_settings

    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("WORKDIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        first = get_settings()
        instance_file = tmp_path / "instance_secrets.env"
        assert instance_file.exists()
        assert stat.S_IMODE(instance_file.stat().st_mode) == 0o600

        get_settings.cache_clear()
        second = get_settings()

        assert second.session_secret == first.session_secret
        assert second.token_encryption_key == first.token_encryption_key
    finally:
        get_settings.cache_clear()


def test_env_runtime_secrets_do_not_create_instance_file(tmp_path, monkeypatch):
    from repohealth.config import get_settings

    monkeypatch.setenv("WORKDIR", str(tmp_path))
    monkeypatch.setenv("SESSION_SECRET", "explicit-session-secret")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=")
    get_settings.cache_clear()
    try:
        settings = get_settings()

        assert settings.session_secret == "explicit-session-secret"
        assert settings.token_encryption_key == "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="
        assert not (tmp_path / "instance_secrets.env").exists()
    finally:
        get_settings.cache_clear()
