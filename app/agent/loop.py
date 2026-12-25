"""Genie's agent loop: one user message in, a streamed reply and tool trace out.

The loop is deliberately plain: call the model, run whatever tools it asks for,
feed the results back, repeat until it answers in words. Everything the tools
enforce (allergens, diet, the confirmation id) applies here too, because the
tools are the same functions the MCP server exposes.
"""
from __future__ import annotations

import json
from typing import Awaitable, Callable

from sqlalchemy import select

from ..cart import cart_payload, get_or_create_cart
from ..config import settings
from ..db import ChatMessage, User, session_scope
from ..tools import TOOL_SPECS, call_tool
from .llm import LLMError, stream_chat
from .prompts import build_system_prompt

Emit = Callable[[dict], Awaitable[None]]

MAX_HISTORY_MESSAGES = 40
CART_TOOLS = {"add_to_cart", "view_cart", "preview_order", "place_order", "cancel_order"}


def _sanitise_history(messages: list[dict]) -> list[dict]:
    """Drop half-finished tool turns.

    A crash between two tool calls, or a client that disconnects mid-turn, can leave
    an assistant message whose tool_calls have no matching tool results. Providers
    reject that shape, which would break the conversation for good. Anything
    incomplete is dropped so the next turn still works.
    """
    cleaned: list[dict] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.get("role") == "assistant" and message.get("tool_calls"):
            ids = [call["id"] for call in message["tool_calls"]]
            results = messages[index + 1:index + 1 + len(ids)]
            complete = (len(results) == len(ids)
                        and all(result.get("role") == "tool" for result in results)
                        and sorted(result.get("tool_call_id") for result in results) == sorted(ids))
            if complete:
                cleaned.append(message)
                cleaned.extend(results)
                index += 1 + len(results)
            else:
                index += 1                 # skip just this message; orphan results fall out below
            continue
        if message.get("role") == "tool":
            index += 1                     # orphan result: skip it
            continue
        cleaned.append(message)
        index += 1
    return cleaned


def _history_message(row: ChatMessage) -> dict:
    """Turn a stored row back into the message shape the model expects."""
    if row.role == "assistant" and row.tool_calls_json:
        return {"role": "assistant", "content": row.content or None,
                "tool_calls": json.loads(row.tool_calls_json)}
    if row.role == "tool":
        return {"role": "tool", "tool_call_id": row.tool_call_id, "content": row.content}
    return {"role": row.role, "content": row.content}


def _summary(name: str, output: dict) -> str:
    """A one-line, human-readable result for the tool trace in the UI."""
    if not output.get("ok", False):
        error = output.get("error", {})
        return error.get("message", "refused")
    if name == "search_restaurants":
        return f"{output.get('count', 0)} restaurants in {output.get('city', '')}"
    if name == "get_menu":
        return f"{output.get('count', 0)} dishes at {output.get('restaurant_name', '')}"
    if name in ("add_to_cart", "view_cart"):
        return f"{output.get('item_count', 0)} items, {output.get('total', 0)} INR"
    if name == "preview_order":
        return f"total {output.get('total', 0)} INR, ETA {output.get('eta_minutes', 0)} min"
    if name == "place_order":
        return f"order {output.get('order_id', '')[:8]} {output.get('status', '')}"
    if name == "track_order":
        return f"{output.get('status', '')}, {output.get('minutes_remaining', '-')} min left"
    if name == "cancel_order":
        return "cancelled"
    return "ok"


async def run_turn(user_id: str, session_id: str, message: str, emit: Emit) -> dict:
    """Run one conversation turn. Returns usage stats for the eval script."""
    stats = {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "latency_ms": 0}

    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            await emit({"type": "error", "message": "unknown user"})
            return stats

        history = list(db.scalars(
            select(ChatMessage).where(ChatMessage.user_id == user.id,
                                      ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.desc()).limit(MAX_HISTORY_MESSAGES)
        ))[::-1]

        messages = [{"role": "system", "content": build_system_prompt(db, user)}]
        messages += _sanitise_history([_history_message(row) for row in history])
        messages.append({"role": "user", "content": message})

        db.add(ChatMessage(user_id=user.id, session_id=session_id, role="user", content=message))
        db.flush()

        reply_parts: list[str] = []
        previewed_this_turn = False
        seen_calls: dict[str, int] = {}

        async def on_token(text: str) -> None:
            reply_parts.append(text)
            await emit({"type": "token", "text": text})

        try:
            for step in range(settings.agent_max_steps):
                result = await stream_chat(messages, TOOL_SPECS, on_token=on_token)
                stats["input_tokens"] += result.input_tokens
                stats["output_tokens"] += result.output_tokens
                stats["cost_usd"] += result.cost_usd
                stats["latency_ms"] += result.latency_ms

                if not result.tool_calls:
                    break

                tool_calls = [{
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                    **({"extra_content": call.extra} if call.extra else {}),
                } for call in result.tool_calls]
                messages.append({"role": "assistant", "content": result.text or None,
                                 "tool_calls": tool_calls})
                db.add(ChatMessage(user_id=user.id, session_id=session_id, role="assistant",
                                   content=result.text or "",
                                   tool_calls_json=json.dumps(tool_calls)))

                for call in result.tool_calls:
                    stats["tool_calls"] += 1
                    await emit({"type": "tool_call", "name": call.name,
                                "arguments": call.arguments, "step": step})

                    if call.name == "preview_order":
                        previewed_this_turn = True

                    # Loop guard: a model that keeps making the same call with the same
                    # arguments is stuck. Refuse the repeat, and end the turn if it insists.
                    signature = call.name + ":" + json.dumps(call.arguments, sort_keys=True)
                    seen_calls[signature] = seen_calls.get(signature, 0) + 1
                    if seen_calls[signature] > 2:
                        await emit({"type": "error",
                                    "message": "I got stuck repeating the same step, so I stopped. "
                                               "Try asking again in a slightly different way."})
                        reply = "".join(reply_parts).strip()
                        if reply:
                            db.add(ChatMessage(user_id=user.id, session_id=session_id,
                                               role="assistant", content=reply))
                        await emit({"type": "done", "stats": stats})
                        return stats

                    # Hard rule, in code: an order can never be placed in the same
                    # turn that produced the preview. The user has to answer first.
                    if seen_calls[signature] > 1:
                        output = {"ok": False, "error": {
                            "code": "REPEATED_CALL",
                            "message": ("You already called this exact tool with these arguments. "
                                        "Do not call it again: use the result you have and answer the user.")}}
                    elif call.name == "place_order" and previewed_this_turn:
                        output = {"ok": False, "error": {
                            "code": "CONFIRM_WITH_USER_FIRST",
                            "message": ("You previewed in this same turn. Show the user the cart and total, "
                                        "wait for their yes, then place the order.")}}
                    else:
                        output = call_tool(db, user, call.name, call.arguments)
                        db.flush()

                    await emit({"type": "tool_result", "name": call.name,
                                "ok": bool(output.get("ok")), "summary": _summary(call.name, output)})
                    tool_content = json.dumps(output)[:6000]
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": tool_content})
                    db.add(ChatMessage(user_id=user.id, session_id=session_id, role="tool",
                                       content=tool_content, tool_call_id=call.id))

                    if call.name in CART_TOOLS:
                        cart = get_or_create_cart(db, user)
                        await emit({"type": "cart", "cart": cart_payload(db, cart)})
                    if call.name == "place_order" and output.get("ok"):
                        await emit({"type": "order", "order": output})
            else:
                await emit({"type": "error",
                            "message": "I stopped after too many steps. Try asking in a simpler way."})

        except LLMError as exc:
            await emit({"type": "error", "message": str(exc)})
            return stats

        reply = "".join(reply_parts).strip()
        if reply:
            db.add(ChatMessage(user_id=user.id, session_id=session_id, role="assistant", content=reply))
        await emit({"type": "done", "stats": stats})
        return stats
