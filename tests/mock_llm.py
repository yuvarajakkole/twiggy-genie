"""A scripted stand-in for a chat-completions provider, used by the agent tests.

It speaks the same SSE dialect as OpenAI/Gemini, so the real client code is
exercised without spending a real API key. It follows a fixed, sensible script:
search, menu, add, preview, ask for confirmation, then place on the next turn.
"""
import json
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()


def tool_result(messages, name):
    """Find the most recent tool result for a given tool name."""
    for message in reversed(messages):
        if message.get("role") == "tool":
            try:
                payload = json.loads(message.get("content") or "{}")
            except json.JSONDecodeError:
                continue
            if payload.get("__tool") == name or _looks_like(name, payload):
                return payload
    return None


def _looks_like(name, payload):
    keys = set(payload)
    if name == "search_restaurants":
        return "restaurants" in keys
    if name == "get_menu":
        return "dishes" in keys
    if name == "add_to_cart" or name == "view_cart":
        return "items" in keys and "total" in keys
    if name == "preview_order":
        return "confirmation_id" in keys
    if name == "place_order":
        return "order_id" in keys
    return False


def called_in_turn(messages):
    """Tool names already called since the last user message."""
    names = []
    for message in reversed(messages):
        if message.get("role") == "user":
            break
        for call in message.get("tool_calls") or []:
            names.append(call["function"]["name"])
    return names


def plan(messages):
    """Return (tool_name, arguments) or (None, final_text)."""
    last_user = next((m for m in reversed(messages) if m.get("role") == "user"), {})
    text = (last_user.get("content") or "").lower()
    called = called_in_turn(messages)

    if "where is my order" in text or "status" in text:
        return "track_order", {}

    placed = tool_result(messages, "place_order")
    if placed and placed.get("ok"):
        return None, (f"Done, order {placed.get('order_id', '')[:8]} is {placed.get('status', '').lower()} "
                      f"and should reach you in about {placed.get('eta_minutes', 30)} minutes.")

    if text.strip() in ("yes", "yes please", "confirm", "ok", "place it"):
        preview = tool_result(messages, "preview_order")
        if preview:
            return "place_order", {"confirmation_id": preview["confirmation_id"]}

    if "search_restaurants" not in called:
        return "search_restaurants", {"max_eta_minutes": 40, "limit": 3}
    if "get_menu" not in called:
        search = tool_result(messages, "search_restaurants")
        if search and search.get("restaurants"):
            return "get_menu", {"restaurant_id": search["restaurants"][0]["restaurant_id"], "only_allowed": True}
    if "add_to_cart" not in called:
        menu = tool_result(messages, "get_menu")
        if menu and menu.get("dishes"):
            return "add_to_cart", {"dish_id": menu["dishes"][0]["dish_id"]}
    if "preview_order" not in called:
        return "preview_order", {}

    preview = tool_result(messages, "preview_order") or {}
    placed = tool_result(messages, "place_order")
    if placed:
        return None, (f"Done, order {placed.get('order_id', '')[:8]} is {placed.get('status', '').lower()} "
                      f"and should reach you in about {placed.get('eta_minutes', 30)} minutes.")
    return None, (f"Your cart from {preview.get('restaurant_name', 'the restaurant')} comes to "
                  f"{preview.get('total', 0)} rupees with an ETA of {preview.get('eta_minutes', 30)} minutes. "
                  f"Shall I place it?")


def chunk(delta, finish=None):
    return "data: " + json.dumps({
        "id": "chatcmpl-mock", "object": "chat.completion.chunk", "model": "mock",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }) + "\n\n"


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    messages = body.get("messages", [])
    name, arguments = plan(messages)

    # Some gateways (Gemini's compatibility layer among them) reject stream_options.
    # MOCK_REJECT_STREAM_OPTIONS=1 makes the mock behave that way, so the client's
    # fallback path is exercised by a test rather than by surprise in production.
    if os.getenv("MOCK_REJECT_STREAM_OPTIONS") == "1" and body.get("stream_options"):
        return JSONResponse(status_code=400, content={"error": "stream_options is not supported"})

    if not body.get("stream"):
        if name:
            message = {"role": "assistant", "content": "",
                       "tool_calls": [{"id": "call_mock_1", "type": "function",
                                       "function": {"name": name, "arguments": json.dumps(arguments)}}]}
        else:
            message = {"role": "assistant", "content": arguments}
        return JSONResponse({"id": "chatcmpl-mock", "object": "chat.completion", "model": "mock",
                             "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 500, "completion_tokens": 40}})

    def stream():
        if name:
            yield chunk({"role": "assistant", "content": ""})
            yield chunk({"tool_calls": [{"index": 0, "id": "call_mock_1", "type": "function",
                                         "function": {"name": name, "arguments": ""}}]})
            yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": json.dumps(arguments)}}]})
            yield chunk({}, "tool_calls")
        else:
            yield chunk({"role": "assistant", "content": ""})
            for word in arguments.split(" "):
                yield chunk({"content": word + " "})
            yield chunk({}, "stop")
        yield "data: " + json.dumps({
            "id": "chatcmpl-mock", "object": "chat.completion.chunk", "model": "mock",
            "choices": [], "usage": {"prompt_tokens": 600, "completion_tokens": 60},
        }) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
