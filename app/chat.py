"""The chat endpoint Genie's web page talks to: Server-Sent Events, one event per step."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent.loop import run_turn
from .api import current_user, get_db
from .db import ChatMessage, User

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"


@router.post("/chat")
async def chat(body: ChatRequest, user: User = Depends(current_user)) -> StreamingResponse:
    async def event_stream():
        queue: asyncio.Queue = asyncio.Queue()

        async def emit(event: dict) -> None:
            await queue.put(event)

        async def runner() -> None:
            try:
                await run_turn(user.id, body.session_id, body.message, emit)
            except Exception as exc:                      # never leave the stream hanging
                await queue.put({"type": "error", "message": f"server error: {exc}"})
            finally:
                await queue.put(None)

        task = asyncio.create_task(runner())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            await task

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/chat/history")
def history(session_id: str = "default", user: User = Depends(current_user),
            db: Session = Depends(get_db)) -> dict:
    rows = list(db.scalars(
        select(ChatMessage).where(ChatMessage.user_id == user.id, ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc()).limit(100)
    ))
    return {"ok": True, "messages": [{"role": row.role, "content": row.content,
                                      "at": row.created_at.isoformat()} for row in rows]}
