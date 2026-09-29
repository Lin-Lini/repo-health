"""Read legacy runtime settings; server environment takes precedence for service secrets."""
from __future__ import annotations

from sqlalchemy.orm import Session

from repohealth.api.security import decrypt_token, encrypt_token
from repohealth.config import Settings, get_settings
from repohealth.db import models as m
from repohealth.db.session import get_sessionmaker
from repohealth.logging import get_logger

log = get_logger(__name__)


def ensure_runtime_table(session: Session) -> None:
    from repohealth.db.models import Base

    Base.metadata.create_all(bind=session.get_bind(), tables=[m.RuntimeSetting.__table__])


def runtime_get(session: Session, key: str) -> str:
    ensure_runtime_table(session)
    row = session.get(m.RuntimeSetting, key)
    if row is None:
        return ""
    try:
        return decrypt_token(row.value) if row.encrypted else row.value
    except Exception:  # noqa: BLE001
        log.warning("runtime_setting_unreadable", key=key)
        return ""


def runtime_set(session: Session, key: str, value: str, *, encrypted: bool = False) -> None:
    ensure_runtime_table(session)
    row = session.get(m.RuntimeSetting, key)
    stored = encrypt_token(value) if encrypted else value
    if row is None:
        session.add(m.RuntimeSetting(key=key, value=stored, encrypted=encrypted))
    else:
        row.value = stored
        row.encrypted = encrypted


def sourcecraft_service_token(session: Session | None = None, settings: Settings | None = None) -> str:
    s = settings or get_settings()
    if s.sourcecraft_api_token:
        return s.sourcecraft_api_token
    if s.sourcecraft_pat:
        return s.sourcecraft_pat
    close = False
    if session is None:
        session = get_sessionmaker()()
        close = True
    try:
        return runtime_get(session, "sourcecraft_pat")
    except Exception:  # noqa: BLE001
        return ""
    finally:
        if close:
            session.close()


def sourcecraft_pat_configured(session: Session | None = None, settings: Settings | None = None) -> bool:
    return bool(sourcecraft_service_token(session, settings))
