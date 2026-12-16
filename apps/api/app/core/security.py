"""Cryptographic password hashing, JWT issuance/validation, and token revocation."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from jwt import ExpiredSignatureError, InvalidTokenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings


def normalize_email(email: str) -> str:
    """Normalize email addresses consistently for lookup and storage."""
    return email.strip().lower()


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with per-password salt."""
    encoded = password.encode("utf-8")
    if len(encoded) == 0:
        raise ValueError("Password cannot be empty.")
    if len(encoded) > 72:
        raise ValueError("Password exceeds maximum bcrypt length of 72 bytes.")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(encoded, salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


class TokenRevocationStore:
    """In-memory JWT revocation registry keyed by `jti` with expiration pruning."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._revoked: dict[str, int] = {}

    def revoke(self, jti: str, exp_timestamp: int) -> None:
        """Record a token ID as revoked until its expiration timestamp."""
        now = int(time.time())
        with self._lock:
            self._prune_locked(now)
            self._revoked[jti] = exp_timestamp

    def is_revoked(self, jti: str) -> bool:
        """Return True if the given token ID has been revoked."""
        now = int(time.time())
        with self._lock:
            self._prune_locked(now)
            return jti in self._revoked

    def clear(self) -> None:
        """Reset store (intended for isolated test cleanup)."""
        with self._lock:
            self._revoked.clear()

    def _prune_locked(self, now: int) -> None:
        expired = [token_id for token_id, exp in self._revoked.items() if exp <= now]
        for token_id in expired:
            del self._revoked[token_id]


token_revocation_store = TokenRevocationStore()


class TokenValidationError(Exception):
    """Raised when an access token is missing, invalid, revoked, or expired."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
    expires_delta: timedelta | None = None,
) -> tuple[str, str, int]:
    """Create a signed JWT access token.

    Returns `(token, jti, expires_in_seconds)`.
    """
    settings = get_settings()
    now = datetime.now(UTC)
    delta = expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    expire_at = now + delta
    jti = str(uuid.uuid4())

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "jti": jti,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire_at.timestamp()),
    }
    if organization_id is not None:
        payload["org_id"] = str(organization_id)

    token = jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return token, jti, max(1, int(delta.total_seconds()))


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate and decode a JWT access token, checking signature, expiry, and revocation."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "jti", "exp", "iat", "type"]},
        )
    except ExpiredSignatureError as exc:
        raise TokenValidationError("Access token has expired.") from exc
    except InvalidTokenError as exc:
        raise TokenValidationError("Invalid authentication credentials.") from exc

    if payload.get("type") != "access":
        raise TokenValidationError("Invalid token type.")

    jti = str(payload.get("jti", ""))
    if not jti or token_revocation_store.is_revoked(jti):
        raise TokenValidationError("Access token has been revoked.")

    return payload


async def persist_revoked_token(
    db: AsyncSession,
    *,
    jti: str,
    user_id: uuid.UUID | None,
    exp_timestamp: int,
) -> None:
    """Persist JWT revocation in both the fast in-memory cache and PostgreSQL."""
    from app.models.revoked_token import RevokedToken

    token_revocation_store.revoke(jti, exp_timestamp)
    existing = (
        await db.execute(select(RevokedToken).where(RevokedToken.jti == jti))
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            RevokedToken(
                jti=jti,
                user_id=user_id,
                expires_at=datetime.fromtimestamp(exp_timestamp, tz=UTC),
            )
        )
        await db.flush()


async def is_jti_revoked(db: AsyncSession, jti: str) -> bool:
    """Check in-memory cache and durable PostgreSQL revoked_tokens table."""
    if not jti:
        return True
    if token_revocation_store.is_revoked(jti):
        return True
    from app.models.revoked_token import RevokedToken

    row = (
        await db.execute(select(RevokedToken).where(RevokedToken.jti == jti))
    ).scalar_one_or_none()
    if row is not None:
        token_revocation_store.revoke(jti, int(row.expires_at.timestamp()))
        return True
    return False
