"""End-to-end smoke test against a real uvicorn server and a real MCP client.

Run:  python3 tests/mcp_smoke.py
It starts the app, gets an eval token, drives the eight tools over Streamable HTTP
and prints what happened. Used during development; pytest covers the same ground.
"""
import asyncio
import json
import os
import subprocess
import sys
import time

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["SECRET_KEY"] = "test-secret"
os.environ["DATABASE_URL"] = "sqlite:////tmp/mcp-smoke.db"

PORT = int(os.environ.get("SMOKE_PORT", "8031"))


def wait_for_health(timeout=40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/api/health", timeout=1).status_code == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


async def drive(base, token):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
    async with Client(streamable_http_client(f"{base}/mcp", http_client=http_client)) as client:
        tools = await client.list_tools()
        print("tools:", sorted(t.name for t in tools.tools))

        def payload(result):
            return result.structured_content or json.loads(result.content[0].text)

        search = payload(await client.call_tool("search_restaurants", {"max_eta_minutes": 45, "limit": 3}))
        print("search ok:", search.get("ok"), "count:", search.get("count"))
        first = search["restaurants"][0]
        print("first restaurant:", first["name"], "eta", first["eta_minutes"], "min")

        menu = payload(await client.call_tool("get_menu", {"restaurant_id": first["restaurant_id"],
                                                           "only_allowed": True}))
        dish = menu["dishes"][0]
        print("dish:", dish["name"], dish["price"], "allowed:", dish["allowed_for_you"])

        cart = payload(await client.call_tool("add_to_cart", {"dish_id": dish["dish_id"]}))
        print("cart:", cart.get("item_count"), "items, total", cart.get("total"))

        preview = payload(await client.call_tool("preview_order", {}))
        print("preview total:", preview.get("total"), "confirmation present:", bool(preview.get("confirmation_id")))

        refused = payload(await client.call_tool("place_order", {"confirmation_id": "not-a-real-id"}))
        print("bogus confirmation ->", refused.get("error", {}).get("code"))

        placed = payload(await client.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]}))
        print("placed:", placed.get("ok"), placed.get("status"), placed.get("total"))

        tracked = payload(await client.call_tool("track_order", {"order_id": placed["order_id"]}))
        print("track:", tracked.get("status"), "eta", tracked.get("eta_minutes"))

        cancelled = payload(await client.call_tool("cancel_order", {"order_id": placed["order_id"]}))
        print("cancel:", cancelled.get("status"))


def main():
    db = "/tmp/mcp-smoke.db"
    if os.path.exists(db):
        os.remove(db)
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                             "--port", str(PORT), "--log-level", "warning"], cwd=ROOT)
    try:
        if not wait_for_health():
            print("server did not start")
            return 1
        base = f"http://127.0.0.1:{PORT}"
        token = httpx.post(f"{base}/api/eval/token",
                           json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400},
                           timeout=10).json()
        print("eval token issued:", bool(token.get("token")))
        asyncio.run(drive(base, token["token"]))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
