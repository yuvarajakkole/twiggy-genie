"""End-to-end test of Genie's agent loop, using the scripted mock model.

Proves the plumbing that the real model will use: streaming text, tool calls,
cart events, the preview-then-confirm rule, and order placement on the next turn.
"""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(url, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return True
        except Exception:
            time.sleep(0.3)
    return False


@pytest.fixture(scope="module")
def stack():
    mock_port, app_port = free_port(), free_port()
    mock = subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.mock_llm:app", "--host", "127.0.0.1",
                             "--port", str(mock_port), "--log-level", "warning"], cwd=str(ROOT))
    db_path = "/tmp/twiggy-agent-pytest.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}", SECRET_KEY="agent-test-secret-key-123456",
               LLM_API_KEY="test-key", LLM_BASE_URL=f"http://127.0.0.1:{mock_port}/v1", LLM_MODEL="mock")
    app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                            "--port", str(app_port), "--log-level", "warning"], cwd=str(ROOT), env=env)
    try:
        assert wait_for(f"http://127.0.0.1:{mock_port}/docs"), "mock model did not start"
        assert wait_for(f"http://127.0.0.1:{app_port}/api/health"), "app did not start"
        yield f"http://127.0.0.1:{app_port}"
    finally:
        for proc in (app, mock):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def chat(base, token, message, session="test-session"):
    events = []
    with httpx.Client(timeout=60) as client:
        with client.stream("POST", f"{base}/api/chat",
                           headers={"Authorization": f"Bearer {token}"},
                           json={"message": message, "session_id": session}) as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
    return events


def test_agent_previews_then_places_on_the_next_turn(stack):
    token = httpx.post(f"{stack}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"],
                                                        "city": "Bengaluru", "budget": 500}).json()["token"]

    first = chat(stack, token, "order something spicy under 300 that arrives in 30 minutes, no peanuts")
    names = [event["name"] for event in first if event["type"] == "tool_call"]
    assert names[:4] == ["search_restaurants", "get_menu", "add_to_cart", "preview_order"]
    assert "place_order" not in names, "an order must never be placed in the same turn as the preview"

    text = "".join(event["text"] for event in first if event["type"] == "token")
    assert "Shall I place it" in text

    carts = [event["cart"] for event in first if event["type"] == "cart"]
    assert carts and carts[-1]["total"] > 0

    second = chat(stack, token, "yes")
    second_names = [event["name"] for event in second if event["type"] == "tool_call"]
    assert "place_order" in second_names
    orders = [event["order"] for event in second if event["type"] == "order"]
    assert orders and orders[0]["status"] == "PLACED"

    done = [event for event in second if event["type"] == "done"]
    assert done and done[0]["stats"]["tool_calls"] >= 1


def test_agent_reports_tool_refusals_without_breaking(stack):
    token = httpx.post(f"{stack}/api/eval/token", json={"diet": "jain", "allergens": ["dairy"],
                                                        "city": "Mumbai", "budget": 400}).json()["token"]
    events = chat(stack, token, "get me a light jain lunch", session="jain-session")
    results = [event for event in events if event["type"] == "tool_result"]
    assert results, "the agent should have called at least one tool"
    assert any(event["type"] == "done" for event in events)


def test_history_sanitises_half_finished_tool_turns():
    from app.agent.loop import _sanitise_history

    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "view_cart", "arguments": "{}"}},
            {"id": "b", "type": "function", "function": {"name": "view_cart", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "a", "content": "{}"},      # b never arrived
        {"role": "user", "content": "again"},
    ]
    cleaned = _sanitise_history(messages)
    roles = [message["role"] for message in cleaned]
    assert roles == ["user", "user"], "the half-finished tool turn and its orphan result are dropped"


def test_client_falls_back_when_the_provider_rejects_stream_options():
    """Gemini's compatibility layer refuses stream_options; the client must still answer."""
    import asyncio

    mock_port = free_port()
    env = dict(os.environ, MOCK_REJECT_STREAM_OPTIONS="1")
    mock = subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.mock_llm:app", "--host", "127.0.0.1",
                             "--port", str(mock_port), "--log-level", "warning"], cwd=str(ROOT), env=env)
    try:
        assert wait_for(f"http://127.0.0.1:{mock_port}/docs"), "mock model did not start"
        os.environ["LLM_BASE_URL"] = f"http://127.0.0.1:{mock_port}/v1"
        os.environ["LLM_API_KEY"] = "test-key"
        os.environ["LLM_MODEL"] = "mock"

        from app.agent.llm import stream_chat
        from app.config import settings
        settings.llm_base_url = os.environ["LLM_BASE_URL"]
        settings.llm_api_key = "test-key"

        tokens = []

        async def collect(text):
            tokens.append(text)

        result = asyncio.run(stream_chat([{"role": "user", "content": "hello"}], [], on_token=collect))
        # The mock answers with a tool call for a fresh conversation; what matters here
        # is that the non-streaming fallback returned a parsed result with usage at all.
        assert result.tool_calls or result.text, "the fallback must still return a parsed answer"
        assert result.input_tokens > 0 and result.output_tokens > 0
    finally:
        mock.terminate()
        try:
            mock.wait(timeout=10)
        except subprocess.TimeoutExpired:
            mock.kill()
