"""Chat endpoints: non-streaming, SSE streaming, history, deletion (spec section 5)."""
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.orm import Conversation, Message, User
from app.models.schemas import (
    ApiResponse,
    ChatRequest,
    ChatResponse,
    ConversationSummary,
    MessageOut,
)
from app.observability import get_logger, set_request_id
from app.security import get_current_user, user_profile

logger = get_logger()
router = APIRouter(tags=["chat"])


async def _get_or_create_conversation(db: AsyncSession, user: User,
                                      conversation_id: str | None, message: str) -> Conversation:
    if conversation_id:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user.id
            )
        )
        conversation = result.scalar_one_or_none()
        if conversation is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail={"code": "NOT_FOUND", "message": "Conversation not found"})
        return conversation
    conversation = Conversation(user_id=user.id, title=message[:80])
    db.add(conversation)
    await db.commit()
    return conversation


@router.post("/chat", response_model=ApiResponse)
async def chat(payload: ChatRequest, request: Request,
               user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    request_id = str(uuid.uuid4())
    set_request_id(request_id)
    from app.observability.logging import correlation_id_ctx
    correlation_id_ctx.set(request_id)

    conversation = await _get_or_create_conversation(db, user, payload.conversation_id, payload.message)
    state = await container.agent.run(payload.message, user_profile(user), db)

    answer = state["answer"]
    citations = [c.model_dump() for c in state.get("citations", [])]
    db.add(Message(conversation_id=conversation.id, role="user", content=payload.message))
    db.add(Message(conversation_id=conversation.id, role="assistant", content=answer,
                   citations=citations, request_id=request_id))
    conversation.updated_at = datetime.now(timezone.utc)
    await db.commit()

    response = ChatResponse(
        answer=answer,
        citations=state.get("citations", []),
        conversation_id=conversation.id,
        request_id=request_id,
        tools_used=state.get("tools_used", []),
        classification=state.get("classification", ""),
    )
    return ApiResponse(success=True, data=response.model_dump(mode="json"))


@router.post("/chat/stream")
async def chat_stream(payload: ChatRequest, request: Request,
                      user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    """SSE stream: emits pipeline events then answer tokens (FR-033)."""
    container = request.app.state.container
    request_id = str(uuid.uuid4())
    set_request_id(request_id)
    from app.observability.logging import correlation_id_ctx
    correlation_id_ctx.set(request_id)
    conversation = await _get_or_create_conversation(db, user, payload.conversation_id, payload.message)

    async def event_source():
        # Step 1: Run the tool pipeline (classify → plan → tools) synchronously.
        # We do NOT pass the LLM generator through LangGraph state — doing so
        # serializes/breaks the async generator. Instead we get context+citations
        # here, then open the LLM stream directly below.
        state = await container.agent.run_pipeline(payload.message, user_profile(user), db)
        citations = [c.model_dump(mode="json") for c in state.get("citations", [])]
        meta = {
            "type": "meta",
            "conversation_id": conversation.id,
            "request_id": request_id,
            "classification": state.get("classification"),
            "tools_used": state.get("tools_used", []),
            "citations": citations,
        }
        yield f"data: {json.dumps(meta)}\n\n"

        # Step 2: Build the prompt and open the LLM stream directly.
        system, user_prompt = container.agent.build_answer_prompt(state)
        answer = ""
        try:
            async for chunk in container.agent.stream_answer(system, user_prompt):
                if await request.is_disconnected():
                    logger.debug("client disconnected mid-stream", extra={"extra": {"request_id": request_id}})
                    break
                answer += chunk
                yield f"data: {json.dumps({'type': 'delta', 'delta': chunk})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

        db.add(Message(conversation_id=conversation.id, role="user", content=payload.message))
        db.add(Message(conversation_id=conversation.id, role="assistant", content=answer,
                       citations=citations, request_id=request_id))
        conversation.updated_at = datetime.now(timezone.utc)
        await db.commit()
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/history", response_model=ApiResponse)
async def history(user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Conversation).where(Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc())
    )
    conversations = [
        ConversationSummary(id=c.id, title=c.title, created_at=c.created_at,
                           updated_at=getattr(c, 'updated_at', None)).model_dump(mode="json")
        for c in result.scalars().all()
    ]
    return ApiResponse(success=True, data=conversations)


@router.get("/chat/history/{conversation_id}", response_model=ApiResponse)
async def conversation_messages(conversation_id: str, user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id,
                                   Conversation.user_id == user.id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "NOT_FOUND", "message": "Conversation not found"})
    result = await db.execute(
        select(Message).where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )
    messages = [
        MessageOut(id=m.id, role=m.role, content=m.content, citations=m.citations,
                   created_at=m.created_at).model_dump(mode="json")
        for m in result.scalars().all()
    ]
    return ApiResponse(success=True, data=messages)


@router.delete("/chat/{conversation_id}", response_model=ApiResponse)
async def delete_conversation(conversation_id: str, user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    # Verify ownership before deletion
    result = await db.execute(
        select(Conversation.id).where(Conversation.id == conversation_id,
                                      Conversation.user_id == user.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "NOT_FOUND", "message": "Conversation not found"})

    # Delete associated messages first to satisfy foreign key constraints
    await db.execute(
        delete(Message).where(Message.conversation_id == conversation_id)
    )
    
    # Delete the conversation
    await db.execute(
        delete(Conversation).where(Conversation.id == conversation_id)
    )
    await db.commit()
    return ApiResponse(success=True, message="Conversation deleted")

