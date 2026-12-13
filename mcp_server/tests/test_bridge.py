"""Bridge end to end: stdio client (like Claude Desktop) -> bridge -> auth gate -> HTTP server.

The auth gate stands in for the Databricks Apps proxy: it rejects any request without the
expected Bearer token, so this proves the bridge attaches a token to every request.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import httpx
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "test-token-123"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _auth_gate(upstream: str, seen: list) -> Starlette:
    async def proxy(request: Request) -> Response:
        auth = request.headers.get("authorization")
        seen.append(auth)
        if auth != f"Bearer {TOKEN}":
            return Response("unauthorized", status_code=401)
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.request(request.method, upstream + request.url.path,
                                     content=await request.body(), headers=headers)
        drop = {"content-length", "transfer-encoding", "content-encoding", "connection"}
        return Response(r.content, status_code=r.status_code,
                        headers={k: v for k, v in r.headers.items() if k.lower() not in drop})

    return Starlette(routes=[Route("/{path:path}", proxy, methods=["GET", "POST", "DELETE"])])


async def _via_bridge(url: str, token: str):
    env = {**os.environ, "DATABRICKS_BRIDGE_STATIC_TOKEN": token}
    params = StdioServerParameters(command=sys.executable,
                                   args=[str(ROOT / "bridge" / "databricks_bridge.py"), "--url", url], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            init = await s.initialize()
            tools = [t.name for t in (await s.list_tools()).tools]
            ok = await s.call_tool("calculate_sample_size",
                                   {"metric_type": "binary", "baseline": 0.05, "mde_relative": 0.05})
            bad = await s.call_tool("get_metric_baseline", {"metric": "conv_rate"})
            res = await s.read_resource("methodology://sample-size")
            prompt = await s.get_prompt("plan_experiment", {"hypothesis": "shortcut lifts scans"})
            return init, tools, ok, bad, res, prompt


def test_bridge_forwards_with_token():
    server_port, gate_port = _free_port(), _free_port()
    srv = subprocess.Popen([sys.executable, "server.py", "--transport", "http"], cwd=ROOT,
                           env={**os.environ, "DATABRICKS_APP_PORT": str(server_port)},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen: list = []
    gate = uvicorn.Server(uvicorn.Config(_auth_gate(f"http://127.0.0.1:{server_port}", seen),
                                         host="127.0.0.1", port=gate_port, log_level="error"))
    threading.Thread(target=gate.run, daemon=True).start()
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{server_port}/health", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        while not gate.started:
            time.sleep(0.05)

        init, tools, ok, bad, res, prompt = asyncio.run(_via_bridge(f"http://127.0.0.1:{gate_port}/mcp", TOKEN))

        assert init.serverInfo.name == "experiment-design"          # remote identity passed through
        assert "list_metrics" in init.instructions                  # remote instructions passed through
        assert set(tools) == {"list_metrics", "get_metric_baseline", "calculate_sample_size",
                              "calculate_mde", "estimate_duration"}
        assert not ok.isError and 120_000 < json.loads(ok.content[0].text)["n_control"] < 124_000
        assert bad.isError and "Did you mean" in bad.content[0].text  # errors keep isError
        assert "Bonferroni" in res.contents[0].text
        assert "shortcut lifts scans" in prompt.messages[0].content.text
        assert seen and all(a == f"Bearer {TOKEN}" for a in seen)   # every request carried the token
    finally:
        gate.should_exit = True
        srv.terminate()
        srv.wait(timeout=10)


def test_bridge_without_token_is_rejected():
    """With a wrong token the gate returns 401 and the tool list call fails instead of hanging."""
    server_port, gate_port = _free_port(), _free_port()
    seen: list = []
    gate = uvicorn.Server(uvicorn.Config(_auth_gate(f"http://127.0.0.1:{server_port}", seen),
                                         host="127.0.0.1", port=gate_port, log_level="error"))
    threading.Thread(target=gate.run, daemon=True).start()
    try:
        while not gate.started:
            time.sleep(0.05)

        async def attempt():
            env = {**os.environ, "DATABRICKS_BRIDGE_STATIC_TOKEN": "wrong"}
            params = StdioServerParameters(command=sys.executable, env=env, args=[
                str(ROOT / "bridge" / "databricks_bridge.py"), "--url", f"http://127.0.0.1:{gate_port}/mcp"])
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    try:
                        await asyncio.wait_for(s.list_tools(), timeout=30)
                        return "listed"
                    except Exception as exc:  # McpError from the bridge
                        return f"error: {exc}"

        outcome = asyncio.run(attempt())
        assert outcome.startswith("error"), outcome
        assert seen and all(a == "Bearer wrong" for a in seen)
    finally:
        gate.should_exit = True
