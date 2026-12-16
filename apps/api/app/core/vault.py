"""Symmetric Fernet encryption helper for storing provider/repository secrets safely."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _derive_fernet_key() -> bytes:
    """Derive a 32-byte urlsafe base64 Fernet key from MASTER_ENCRYPTION_KEY / ZYVERA_VAULT_KEY."""
    settings = get_settings()
    raw_secret = (
        getattr(settings, "master_encryption_key", None)
        or getattr(settings, "zyvera_vault_key", None)
    )
    if not raw_secret:
        if settings.app_env.lower() not in {"development", "test", "local"}:
            raise RuntimeError(
                "MASTER_ENCRYPTION_KEY (or ZYVERA_VAULT_KEY) must be configured outside development/test."
            )
        raw_secret = settings.jwt_secret_key
    digest = hashlib.sha256(raw_secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_secret(plaintext: str) -> tuple[str, str]:
    """Encrypt a secret string and return `(ciphertext, safe_hint)`."""
    cleaned = plaintext.strip()
    if not cleaned:
        raise ValueError("Secret value cannot be empty.")
    token = Fernet(_derive_fernet_key()).encrypt(cleaned.encode("utf-8")).decode("utf-8")
    hint = f"...{cleaned[-4:]}" if len(cleaned) >= 6 else "configured"
    return token, hint


def decrypt_secret(ciphertext: str | None) -> str | None:
    """Decrypt a stored secret ciphertext using the configured master key."""
    if not ciphertext:
        return None
    try:
        return Fernet(_derive_fernet_key()).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Stored secret could not be decrypted with the active encryption key.") from exc
