"""Authentication endpoints (API spec section 4)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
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
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    user_profile,
    verify_password,
)

router = APIRouter(tags=["auth"])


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
    user_id = decode_token(payload.refresh_token, expected_type="refresh")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={"code": "AUTHENTICATION_FAILED", "message": "User not found"})
    return ApiResponse(success=True, data=TokenPair(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    ).model_dump())


@router.post("/auth/logout", response_model=ApiResponse)
async def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Revoke the caller's current access token — after this, the token is rejected.
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        from app.security import revoke_token

        await revoke_token(auth_header[7:], db)
    return ApiResponse(success=True, message="Logged out")


@router.get("/auth/me", response_model=ApiResponse)
async def me(user: User = Depends(get_current_user)):
    return ApiResponse(success=True, data=user_profile(user).model_dump())
