"""The single FastAPI app: web API, Genie chat, the MCP server and the static UI."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router as api_router
from .chat import router as chat_router
from .config import BASE_DIR, settings
from .db import init_db
from .mcp_auth import MCPAuthMiddleware
from .mcp_server import mcp
from .seed import seed_if_empty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("twiggy")

STATIC_DIR = BASE_DIR / "app" / "static"

# The MCP app is built once at import time; its session manager is started in the
# FastAPI lifespan below, which is what makes /mcp answer requests.
mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, host="0.0.0.0")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    log.info("database ready: %s", settings.database_url.split("://")[0])
    log.info("seed: %s", seed_if_empty())
    async with mcp.session_manager.run():
        log.info("MCP server listening on %s/mcp", settings.public_base_url)
        yield


app = FastAPI(title="Twiggy Genie", version="1.0.0", lifespan=lifespan)
app.include_router(api_router)
app.include_router(chat_router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/robots.txt")
def robots() -> FileResponse:
    return FileResponse(STATIC_DIR / "robots.txt")


# Mounted last: everything the routes above did not claim belongs to the MCP app,
# which serves POST/GET /mcp for Streamable HTTP clients.
app.mount("/", MCPAuthMiddleware(mcp_app))
