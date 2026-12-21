"""Integration test: the MCP server, driven by a real MCP client over Streamable HTTP.

The app runs in a subprocess so this test exercises the real transport, real
bearer auth and the real tool schemas, not an in-process shortcut.
"""
import asyncio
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
DB_PATH = "/tmp/twiggy-mcp-pytest.db"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    port = free_port()
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{DB_PATH}", SECRET_KEY="mcp-test-secret-key-1234567890")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "warning"], cwd=str(ROOT), env=env)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.3)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_mcp_lists_the_eight_required_tools(server):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    token = httpx.post(f"{server}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"],
                                                         "city": "Bengaluru", "budget": 500}).json()["token"]

    async def run():
        http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        async with Client(streamable_http_client(f"{server}/mcp", http_client=http_client)) as client:
            tools = await client.list_tools()
            names = sorted(t.name for t in tools.tools)
            assert names == ["add_to_cart", "cancel_order", "get_menu", "place_order", "preview_order",
                             "search_restaurants", "track_order", "view_cart"]
            # Every tool publishes a typed input schema and a typed output schema.
            for tool in tools.tools:
                assert tool.input_schema and tool.input_schema.get("type") == "object", tool.name
                assert tool.output_schema and tool.output_schema.get("type") == "object", tool.name

            search = await client.call_tool("search_restaurants", {"max_eta_minutes": 45, "limit": 3})
            payload = search.structured_content or json.loads(search.content[0].text)
            assert payload["ok"] is True and payload["count"] > 0

            restaurant_id = payload["restaurants"][0]["restaurant_id"]
            menu = await client.call_tool("get_menu", {"restaurant_id": restaurant_id, "only_allowed": True})
            menu_payload = menu.structured_content or json.loads(menu.content[0].text)
            dish_id = menu_payload["dishes"][0]["dish_id"]

            cart = await client.call_tool("add_to_cart", {"dish_id": dish_id})
            cart_payload = cart.structured_content or json.loads(cart.content[0].text)
            assert cart_payload["item_count"] == 1

            preview = await client.call_tool("preview_order", {})
            preview_payload = preview.structured_content or json.loads(preview.content[0].text)
            confirmation = preview_payload["confirmation_id"]

            refused = await client.call_tool("place_order", {"confirmation_id": "bogus"})
            refused_payload = refused.structured_content or json.loads(refused.content[0].text)
            assert refused_payload["error"]["code"] == "CONFIRMATION_INVALID"

            placed = await client.call_tool("place_order", {"confirmation_id": confirmation})
            placed_payload = placed.structured_content or json.loads(placed.content[0].text)
            assert placed_payload["ok"] is True and placed_payload["status"] == "PLACED"

            tracked = await client.call_tool("track_order", {"order_id": placed_payload["order_id"]})
            tracked_payload = tracked.structured_content or json.loads(tracked.content[0].text)
            assert tracked_payload["status"] in ("PLACED", "ACCEPTED", "PREPARING")

            cancelled = await client.call_tool("cancel_order", {"order_id": placed_payload["order_id"]})
            cancelled_payload = cancelled.structured_content or json.loads(cancelled.content[0].text)
            assert cancelled_payload["status"] == "CANCELLED"

    asyncio.run(run())


def test_mcp_rejects_missing_or_bad_tokens(server):
    # At the transport: no token means 401 before the MCP app sees the request.
    no_token = httpx.post(f"{server}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          headers={"Accept": "application/json, text/event-stream"}, timeout=10)
    assert no_token.status_code == 401
    assert "bearer" in no_token.headers.get("www-authenticate", "").lower()
    assert no_token.json()["error"]["code"] == "UNAUTHORIZED"

    bad_token = httpx.post(f"{server}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                           headers={"Authorization": "Bearer not-a-token",
                                    "Accept": "application/json, text/event-stream"}, timeout=10)
    assert bad_token.status_code == 401

    # And the official client cannot even start a session with a bad token.
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async def run():
        http_client = httpx2.AsyncClient(headers={"Authorization": "Bearer not-a-token"})
        async with Client(streamable_http_client(f"{server}/mcp", http_client=http_client)) as client:
            await client.call_tool("view_cart", {})

    with pytest.raises(Exception):
        asyncio.run(run())
