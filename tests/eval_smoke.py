"""Run the eval script against the mock model, to prove the harness itself works.

This checks plumbing only (does every intent get a user, a conversation, a score),
never the numbers: the honest run needs the real model.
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
    db_path = "/tmp/twiggy-eval-smoke.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}", SECRET_KEY="eval-smoke-secret-1234567890",
               LLM_API_KEY="test-key", LLM_BASE_URL=f"http://127.0.0.1:{mock_port}/v1", LLM_MODEL="mock")
    app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                            "--port", str(app_port), "--log-level", "warning"], cwd=str(ROOT), env=env)
    try:
        assert wait_for(f"http://127.0.0.1:{app_port}/api/health"), "app did not start"
        result = subprocess.run([sys.executable, "evals/run_evals.py", "--base-url",
                                 f"http://127.0.0.1:{app_port}", "--limit", "3",
                                 "--out", "/tmp/eval-smoke.json"], cwd=str(ROOT))
        return result.returncode
    finally:
        for proc in (app, mock):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
