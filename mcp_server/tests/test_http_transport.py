"""Streamable HTTP as Databricks Apps serves it: requests arrive with Host: <app>.databricksapps.com.

Regression test: FastMCP's localhost-only Host check rejected these with HTTP 421.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_HOST = "mcp-experiment-design-1234.aws.databricksapps.com"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "1"}}}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_http_accepts_databricks_app_host():
    port = _free_port()
    env = {**os.environ, "DATABRICKS_APP_PORT": str(port)}
    proc = subprocess.Popen([sys.executable, "server.py", "--transport", "http"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                    assert json.loads(r.read())["status"] == "ok"
                break
            except OSError:
                time.sleep(0.2)
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp", data=json.dumps(INIT).encode(), method="POST",
            headers={"Host": APP_HOST, "Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream"})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 200
            assert "experiment-design" in r.read().decode()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
