"""Project chat endpoint (RAG over vault + repo map)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(request: Request, body: ChatRequest):
    try:
        result = await request.app.state.chat_service.ask(body.project_id, body.question)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    return ChatResponse(**result)
