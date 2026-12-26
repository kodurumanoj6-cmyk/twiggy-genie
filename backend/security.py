"""Password hashing and secure opaque bearer-token management."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.config import AUTH_TOKEN_TTL_DAYS
from backend.models import AuthToken, User


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Hash a password with scrypt using a per-user random salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt),
        n=2**14,
        r=8,
        p=1,
        dklen=64,
    )
    return derived.hex(), salt


def verify_password(password: str, expected_hash: str, salt: str) -> bool:
    """Constant-time password verification."""
    candidate, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate, expected_hash)


def hash_token(raw_token: str) -> str:
    """Hash bearer tokens with SHA-256 before storing in the database."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_token(db: Session, user: User, label: str = "session") -> str:
    """Create and persist a CSPRNG bearer token for a user."""
    raw_token = f"tg_{secrets.token_urlsafe(32)}"
    token_row = AuthToken(
        id=str(uuid.uuid4()),
        user_id=user.id,
        token_hash=hash_token(raw_token),
        label=label,
        expires_at=datetime.now(timezone.utc) + timedelta(days=AUTH_TOKEN_TTL_DAYS),
        revoked=False,
    )
    db.add(token_row)
    db.commit()
    return raw_token


def resolve_user_from_token(db: Session, raw_token: str | None) -> User | None:
    """Look up a non-revoked, non-expired token and return its owning User."""
    if not raw_token:
        return None
    token_hash_val = hash_token(raw_token.strip())
    token_row = (
        db.query(AuthToken)
        .filter(AuthToken.token_hash == token_hash_val, AuthToken.revoked.is_(False))
        .first()
    )
    if not token_row:
        return None
    if token_row.expires_at is not None:
        expires = token_row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            return None
    return db.query(User).filter(User.id == token_row.user_id).first()


def revoke_token(db: Session, raw_token: str) -> bool:
    """Revoke an active bearer token."""
    token_hash_val = hash_token(raw_token.strip())
    token_row = db.query(AuthToken).filter(AuthToken.token_hash == token_hash_val).first()
    if not token_row:
        return False
    token_row.revoked = True
    db.commit()
    return True
