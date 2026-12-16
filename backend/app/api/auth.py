"""Authentication endpoints (API spec section 4)."""
from fastapi import APIRouter, Body, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.orm import User
from app.models.schemas import (
    ApiResponse,
    LoginRequest,
    RefreshRequest,
    TokenPair,
    UserProfile,
)
from app.security import (
    bearer,
    create_access_token,
    create_refresh_token,
    decode_token_payload,
    get_current_user,
    is_revoked,
    revoke_payload,
    user_profile,
    verify_password,
)

router = APIRouter(tags=["auth"])


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


@router.post("/auth/login", response_model=ApiResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_FAILED", "message": "Invalid email or password"},
        )
    tokens = TokenPair(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )
    return ApiResponse(success=True, data={
        **tokens.model_dump(),
        "user": user_profile(user).model_dump(),
    })


@router.post("/auth/refresh", response_model=ApiResponse)
async def refresh(payload: RefreshRequest, db: AsyncSession = Depends(get_db)):
    token_payload = decode_token_payload(payload.refresh_token, expected_type="refresh")
    if await is_revoked(token_payload, db):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_FAILED",
                    "message": "Refresh token has been revoked"},
        )
    user_id = token_payload["sub"]
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={"code": "AUTHENTICATION_FAILED", "message": "User not found"})

    tokens = TokenPair(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )
    try:
        # Consume the old refresh jti and issue the replacement pair in one
        # transaction. A replay racing this request collides on the
        # revoked_tokens primary key and is rolled back.
        await revoke_payload(token_payload, db, commit=False)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_FAILED",
                    "message": "Refresh token has already been used"},
        )
    return ApiResponse(success=True, data=tokens.model_dump())


@router.post("/auth/logout", response_model=ApiResponse)
async def logout(
    payload: LogoutRequest | None = Body(default=None),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
):
    """Revoke the caller's access token and (when supplied) refresh token.

    Logout is intentionally tolerant of an expired access token: possession of
    a valid refresh token is sufficient to revoke it. At least one valid token
    is required so unauthenticated callers receive 401.
    """
    access_payload: dict | None = None
    refresh_payload: dict | None = None
    if credentials is not None:
        try:
            access_payload = decode_token_payload(
                credentials.credentials, expected_type="access"
            )
        except HTTPException:
            access_payload = None
    if payload is not None and payload.refresh_token:
        try:
            refresh_payload = decode_token_payload(
                payload.refresh_token, expected_type="refresh"
            )
        except HTTPException:
            refresh_payload = None

    if (
        access_payload is not None
        and refresh_payload is not None
        and access_payload["sub"] != refresh_payload["sub"]
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_FAILED",
                    "message": "Tokens do not belong to the same user"},
        )

    token_payloads = [
        item for item in (access_payload, refresh_payload) if item is not None
    ]
    if not token_payloads:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_FAILED", "message": "Not authenticated"},
        )

    try:
        for token_payload in token_payloads:
            if not await is_revoked(token_payload, db):
                await revoke_payload(token_payload, db, commit=False)
        await db.commit()
    except IntegrityError:
        # A concurrent logout already recorded one of the jtis; logout is
        # idempotent, so treat the race as success.
        await db.rollback()
    return ApiResponse(success=True, message="Logged out")


@router.get("/auth/me", response_model=ApiResponse)
async def me(user: User = Depends(get_current_user)):
    return ApiResponse(success=True, data=user_profile(user).model_dump())
