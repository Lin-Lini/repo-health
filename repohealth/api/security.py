"""Шифрование токенов пользователей (AES-GCM через cryptography при наличии, иначе отказ)."""
from __future__ import annotations

import base64
import os

from repohealth.config import get_settings


def _key() -> bytes:
    raw = get_settings().token_encryption_key
    if not raw:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY не задан")
    return base64.b64decode(raw)


def encrypt_token(token: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, token.encode(), b"repohealth")
    return base64.b64encode(nonce + ct).decode()


def decrypt_token(blob: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    data = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(data[:12], data[12:], b"repohealth").decode()


def load_user_token(credential_id: str) -> str | None:
    from repohealth.db import models as m
    from repohealth.db.session import session_scope

    with session_scope() as session:
        cred = session.get(m.UserCredential, credential_id)
        if not cred:
            return None
        return decrypt_token(cred.encrypted_token)
