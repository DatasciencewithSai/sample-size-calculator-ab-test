"""Local stdio bridge: Claude Desktop / Claude Code  <->  MCP server on Databricks Apps.

Why it exists: a Databricks App only accepts requests carrying a Databricks OAuth token.
Claude's native custom connectors need an OAuth app connection created in the Databricks
account console (not available on Free Edition), and pasted tokens expire after about an hour.

This bridge runs on your machine as a normal local (stdio) MCP server. For every request it
gets a fresh token from your Databricks CLI login (refreshed automatically by databricks-sdk)
and forwards the call to the remote server over Streamable HTTP. Claude sees the remote
server's tools, resources and prompts as if they were local.

Setup (once):
    pip install "mcp>=1.10,<2" databricks-sdk
    databricks auth login --host https://<workspace-host> --profile free

Run (Claude starts it for you; see README):
    python databricks_bridge.py --url https://<app>.databricksapps.com/mcp --profile free
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys
from typing import Any

import mcp.types as types
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server

# stdout carries the MCP protocol; logs must go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s bridge %(message)s")
log = logging.getLogger("databricks_bridge")


class TokenSource:
    """Authorization headers for each request.

    Default: databricks-sdk with a CLI profile (U2M OAuth, refreshed automatically).
    Testing: set DATABRICKS_BRIDGE_STATIC_TOKEN to send a fixed token instead.
    """

    def __init__(self, profile: str | None):
        self.static = os.environ.get("DATABRICKS_BRIDGE_STATIC_TOKEN")
        self.cfg = None
        if not self.static:
            from databricks.sdk.core import Config

            self.cfg = Config(profile=profile)  # reads ~/.databrickscfg

    def headers(self) -> dict[str, str]:
        if self.static is not None:
            return {"Authorization": f"Bearer {self.static}"} if self.static else {}
        return dict(self.cfg.authenticate())  # type: ignore[union-attr]


class Remote:
    """Opens a short-lived session to the remote server per request (the server is stateless),
    so every call carries a freshly minted token."""

    def __init__(self, url: str, tokens: TokenSource, timeout: float = 120):
        self.url, self.tokens, self.timeout = url, tokens, timeout
        self.init: types.InitializeResult | None = None

    @contextlib.asynccontextmanager
    async def session(self):
        headers = await asyncio.to_thread(self.tokens.headers)
        async with streamablehttp_client(self.url, headers=headers, timeout=30,
                                         sse_read_timeout=self.timeout) as (read, write, _):
            async with ClientSession(read, write) as s:
                self.init = await s.initialize()
                yield s


def build_server(remote: Remote, name: str, instructions: str | None) -> Server:
    server: Server = Server(name, instructions=instructions)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        async with remote.session() as s:
            return (await s.list_tools()).tools

    # Input is validated by the remote server; skip a second validation here.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        async with remote.session() as s:
            return await s.call_tool(name, arguments)

    @server.list_resources()
    async def list_resources() -> list[types.Resource]:
        async with remote.session() as s:
            return (await s.list_resources()).resources

    @server.read_resource()
    async def read_resource(uri):  # returns contents for the low-level server to wrap
        from mcp.server.lowlevel.helper_types import ReadResourceContents

        async with remote.session() as s:
            result = await s.read_resource(uri)
        out = []
        for c in result.contents:
            if isinstance(c, types.TextResourceContents):
                out.append(ReadResourceContents(content=c.text, mime_type=c.mimeType))
            else:
                import base64

                out.append(ReadResourceContents(content=base64.b64decode(c.blob), mime_type=c.mimeType))
        return out

    @server.list_prompts()
    async def list_prompts() -> list[types.Prompt]:
        async with remote.session() as s:
            return (await s.list_prompts()).prompts

    @server.get_prompt()
    async def get_prompt(name: str, arguments: dict[str, str] | None) -> types.GetPromptResult:
        async with remote.session() as s:
            return await s.get_prompt(name, arguments)

    return server


async def run(url: str, profile: str | None) -> None:
    remote = Remote(url, TokenSource(profile))
    # Fetch the remote server's identity and instructions once, so Claude gets them too.
    try:
        async with remote.session():
            pass
        name, instructions = remote.init.serverInfo.name, remote.init.instructions
        log.info("connected to remote server '%s' at %s", name, url)
    except Exception as exc:  # start anyway; each call will surface the real error to Claude
        log.error("could not reach %s at startup: %s", url, exc)
        name, instructions = "databricks-bridge", None

    server = build_server(remote, name, instructions)
    async with stdio_server() as (read, write):
        await server.run(read, write, InitializationOptions(
            server_name=name, server_version="bridge-1.0",
            capabilities=server.get_capabilities(NotificationOptions(), {}),
            instructions=instructions,
        ))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="Remote MCP endpoint, e.g. https://<app>.databricksapps.com/mcp")
    p.add_argument("--profile", default=os.environ.get("DATABRICKS_CONFIG_PROFILE"),
                   help="Databricks CLI profile from ~/.databrickscfg (e.g. free)")
    args = p.parse_args()
    asyncio.run(run(args.url, args.profile))


if __name__ == "__main__":
    main()
