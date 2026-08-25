"""Administrative endpoints (spec section 11) and observability (section 12)."""
import time
from collections import deque

import httpx
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models.orm import User
from app.models.schemas import ApiResponse, ROLES, UserCreate, UserUpdate, PasswordReset
from app.observability.metrics import render_metrics
from app.security import get_current_user, require_roles, hash_password
from fastapi import HTTPException, status

router = APIRouter(tags=["admin"])
settings = get_settings()

# In-memory ring buffer of recent structured log lines for the admin console.
RECENT_LOGS: deque = deque(maxlen=500)
_started_at = time.time()


@router.get("/health", response_model=ApiResponse)
async def health():
    return ApiResponse(success=True, data={"status": "ok", "service": "backend"})


@router.get("/ready", response_model=ApiResponse)
async def ready(request: Request, db: AsyncSession = Depends(get_db)):
    checks: dict[str, str] = {}
    try:
        await db.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "error"
    container = getattr(request.app.state, "container", None)
    if container:
        try:
            checks["qdrant"] = "ok" if await container.vector_store.count() >= 0 else "error"
        except Exception:
            checks["qdrant"] = "error"
        graph = await container.graph_client.health()
        checks["neo4j"] = graph["status"]
    is_ready = all(v == "ok" for v in checks.values())
    response = ApiResponse(success=is_ready,
                           data={"status": "ready" if is_ready else "degraded", "checks": checks})
    return response


@router.get("/live", response_model=ApiResponse)
async def live():
    return ApiResponse(success=True, data={"status": "alive"})


@router.get("/metrics")
async def metrics():
    content, media_type = render_metrics()
    return Response(content=content, media_type=media_type)


@router.get("/admin/status", response_model=ApiResponse)
async def admin_status(request: Request, user: User = Depends(require_roles("Administrator")),
                       db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    components: dict[str, dict] = {}

    try:
        await db.execute(text("SELECT 1"))
        components["postgresql"] = {"status": "ok"}
    except Exception as exc:
        components["postgresql"] = {"status": "error", "detail": str(exc)}

    try:
        count = await container.vector_store.count()
        components["qdrant"] = {"status": "ok", "points": count}
    except Exception as exc:
        components["qdrant"] = {"status": "error", "detail": str(exc)}

    components["neo4j"] = await container.graph_client.health()

    for name, url in (("embedding-service", f"{settings.embedding_service_url}/health"),
                      ("reranker-service", f"{settings.reranker_service_url}/health")):
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(url)
                components[name] = response.json()
        except httpx.HTTPError as exc:
            components[name] = {"status": "error", "detail": str(exc)}

    overall = "ok" if all(c.get("status") == "ok" for c in components.values()) else "degraded"
    return ApiResponse(success=True, data={
        "status": overall,
        "uptime_seconds": int(time.time() - _started_at),
        "components": components,
    })


@router.get("/admin/collections", response_model=ApiResponse)
async def admin_collections(request: Request,
                            user: User = Depends(require_roles("Administrator"))):
    container = request.app.state.container
    collections = await container.vector_store.list_collections()
    # Per-collection point counts (the old code returned the same global
    # count for every collection name).
    data = []
    for name in collections:
        try:
            points = await container.vector_store.count_collection(name)
        except Exception:
            points = 0
        data.append({"name": name, "points": points})
    return ApiResponse(success=True, data=data)


@router.get("/admin/users", response_model=ApiResponse)
async def admin_users(user: User = Depends(require_roles("Administrator")),
                      db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).order_by(User.created_at))
    users = [{
        "id": u.id, "email": u.email, "full_name": u.full_name,
        "role": u.role, "department": u.department, "country": u.country,
        "is_active": u.is_active, "created_at": u.created_at.isoformat(),
    } for u in result.scalars().all()]
    return ApiResponse(success=True, data=users)


@router.post("/admin/users", response_model=ApiResponse, status_code=201)
async def create_user(payload: UserCreate,
                      user: User = Depends(require_roles("Administrator")),
                      db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == payload.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
    
    new_user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role,
        department=payload.department,
        country=payload.country
    )
    db.add(new_user)
    await db.commit()
    return ApiResponse(success=True, message="User created successfully")


@router.patch("/admin/users/{user_id}", response_model=ApiResponse)
async def update_user(user_id: str, payload: UserUpdate,
                      user: User = Depends(require_roles("Administrator")),
                      db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.id == user_id))
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(target_user, key, value)
        
    await db.commit()
    return ApiResponse(success=True, message="User updated successfully")


@router.post("/admin/users/{user_id}/reset-password", response_model=ApiResponse)
async def reset_password(user_id: str, payload: PasswordReset,
                         user: User = Depends(require_roles("Administrator")),
                         db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.id == user_id))
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    
    target_user.hashed_password = hash_password(payload.new_password)
    await db.commit()
    return ApiResponse(success=True, message="Password reset successfully")


@router.get("/admin/logs", response_model=ApiResponse)
async def admin_logs(level: str | None = None,
                     user: User = Depends(require_roles("Administrator"))):
    logs = list(RECENT_LOGS)
    if level:
        logs = [entry for entry in logs if entry.get("level", "").upper() == level.upper()]
    return ApiResponse(success=True, data=logs[-200:])


@router.get("/admin/roles", response_model=ApiResponse)
async def admin_roles(user: User = Depends(get_current_user)):
    return ApiResponse(success=True, data=ROLES)
