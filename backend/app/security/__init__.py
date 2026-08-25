"""JWT authentication and role-based authorization (FR-001, FR-002, FR-032)."""
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models.orm import RevokedToken, User
from app.models.schemas import UserProfile

bearer = HTTPBearer(auto_error=False)
settings = get_settings()


def _require_secret() -> str:
    """FR-045: refuse to sign/verify tokens without a configured secret."""
    if not settings.secret_key:
        raise RuntimeError(
            "SECRET_KEY is not configured. Set SECRET_KEY in the environment "
            "before using authentication."
        )
    return settings.secret_key


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def _create_token(subject: str, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, _require_secret(), algorithm=settings.algorithm)


def create_access_token(user_id: str) -> str:
    return _create_token(
        user_id, "access", timedelta(minutes=settings.access_token_expire_minutes)
    )


def create_refresh_token(user_id: str) -> str:
    return _create_token(user_id, "refresh", timedelta(days=settings.refresh_token_expire_days))


def _decode_payload(token: str) -> dict:
    try:
        return jwt.decode(token, _require_secret(), algorithms=[settings.algorithm])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc


def decode_token(token: str, expected_type: str = "access") -> str:
    payload = _decode_payload(token)
    if payload.get("type") != expected_type:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong token type")
    subject = payload.get("sub")
    if not subject:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing subject")
    return subject


async def _check_revoked(payload: dict, db: AsyncSession) -> None:
    jti = payload.get("jti")
    if not jti:
        return
    result = await db.execute(select(RevokedToken).where(RevokedToken.jti == jti))
    if result.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")


async def revoke_token(token: str, db: AsyncSession) -> None:
    payload = _decode_payload(token)
    jti = payload.get("jti")
    if jti:
        db.add(RevokedToken(jti=jti, user_id=payload.get("sub", "")))
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.refresh_token_expire_days)
        from sqlalchemy import delete
        await db.execute(delete(RevokedToken).where(RevokedToken.revoked_at < cutoff))
        await db.commit()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    # Decode the JWT once and reuse the payload for both revocation and subject checks.
    payload = _decode_payload(credentials.credentials)
    await _check_revoked(payload, db)
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong token type")
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing subject")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


def require_roles(*roles: str):
    """Dependency factory enforcing role-based authorization (FR-002)."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles and user.role != "Administrator":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted to access this resource",
            )
        return user

    return checker


def user_profile(user: User) -> UserProfile:
    return UserProfile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        country=user.country,
    )
