"""Graph endpoints (spec section 9; FR-022, FR-023)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.models.orm import User
from app.models.schemas import ApiResponse, GraphSearchRequest
from app.security import get_current_user, user_profile

router = APIRouter(tags=["graph"])


@router.post("/graph/search", response_model=ApiResponse)
async def graph_search(payload: GraphSearchRequest, request: Request,
                       user: User = Depends(get_current_user)):
    container = request.app.state.container
    if payload.echo_cypher:
        if user.role != "Administrator":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "AUTHORIZATION_FAILED",
                        "message": "Raw Cypher requires the Administrator role"},
            )
        result = await container.graph_tool.execute(payload.echo_cypher, user_profile(user))
    else:
        result = await container.graph_tool.search(payload.query, user_profile(user))
    return ApiResponse(success=True, data=result)


@router.get("/graph/health", response_model=ApiResponse)
async def graph_health(request: Request):
    container = request.app.state.container
    health = await container.graph_client.health()
    return ApiResponse(success=health["status"] == "ok", data=health,
                       message=health.get("detail"))
