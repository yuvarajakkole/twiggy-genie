"""Drive the UI in headless Chrome and save screenshots, for visual checking.

Usage: python3 tests/ui_shots.py
Starts the mock model and the app, signs in through the real form, sends a
message, and saves two screenshots into /downloads.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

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


def main() -> int:
    mock_port, app_port = free_port(), free_port()
    mock = subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.mock_llm:app", "--host", "127.0.0.1",
                             "--port", str(mock_port), "--log-level", "warning"], cwd=str(ROOT))
    db_path = "/tmp/twiggy-ui.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}", SECRET_KEY="ui-shot-secret-key-1234567890",
               LLM_API_KEY="test-key", LLM_BASE_URL=f"http://127.0.0.1:{mock_port}/v1", LLM_MODEL="mock")
    app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                            "--port", str(app_port), "--log-level", "warning"], cwd=str(ROOT), env=env)
    try:
        assert wait_for(f"http://127.0.0.1:{app_port}/api/health"), "app did not start"
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path="/usr/bin/google-chrome",
                                                args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{app_port}/")
            page.wait_for_timeout(600)
            page.screenshot(path="/downloads/ui-1-login.png")

            page.click("#demoBtn")
            page.wait_for_timeout(900)
            page.screenshot(path="/downloads/ui-2-signed-in.png")

            page.fill("#input", "order something spicy under 300 that arrives in 30 minutes, no peanuts")
            page.click("#send")
            page.wait_for_timeout(3500)
            page.screenshot(path="/downloads/ui-3-chat.png")

            page.fill("#input", "yes")
            page.click("#send")
            page.wait_for_timeout(3500)
            page.screenshot(path="/downloads/ui-4-order.png", full_page=True)

            errors = page.evaluate("window.__errors || []")
            print("console errors:", errors)
            browser.close()
    finally:
        for proc in (app, mock):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
