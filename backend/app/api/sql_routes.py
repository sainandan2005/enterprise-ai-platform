"""SQL tool endpoints (spec section 8; FR-020)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.schemas import ApiResponse, SqlQueryRequest, UserProfile
from app.security import get_current_user, require_roles, user_profile
from app.utils.errors import ValidationError

router = APIRouter(tags=["sql"])


@router.post("/sql/query", response_model=ApiResponse)
async def sql_query(payload: SqlQueryRequest, request: Request,
                    user: UserProfile = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    if payload.sql:
        # Raw SQL bypasses the LLM guard-prompt; only Administrators may run it.
        # Natural-language SQL remains available to every authenticated role but
        # is constrained by the strict table allowlist in SqlTool.validate_sql.
        if user.role != "Administrator":
            from fastapi import HTTPException, status
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "AUTHORIZATION_FAILED",
                        "message": "Raw SQL requires the Administrator role"},
            )
        result = await container.sql_tool.execute(db, payload.sql)
    elif payload.question:
        result = await container.sql_tool.natural_language_query(db, payload.question)
    else:
        raise ValidationError("Provide either 'question' or 'sql'")
    return ApiResponse(success=True, data=result.model_dump(mode="json"))


@router.get("/sql/schema", response_model=ApiResponse)
async def sql_schema(request: Request,
                     user: UserProfile = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    """Discover live schema (SAD §30: schema discovery for the SQL tool)."""
    container = request.app.state.container
    schema = await container.sql_tool.discover_schema(db)
    return ApiResponse(success=True, data=schema)


@router.get("/sql/health", response_model=ApiResponse)
async def sql_health(db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text

    try:
        await db.execute(text("SELECT 1"))
        return ApiResponse(success=True, data={"status": "ok"})
    except Exception as exc:
        return ApiResponse(success=False, message=str(exc), data={"status": "error"})
