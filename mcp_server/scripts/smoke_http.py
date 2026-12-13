"""Call the server over Streamable HTTP, the way a remote client (Claude, an agent) does.

Local:      python scripts/smoke_http.py http://localhost:8000/mcp
Databricks: TOKEN=$(databricks auth token -p <profile> | jq -r .access_token) \
            python scripts/smoke_http.py https://mcp-experiment-design-<id>.databricksapps.com/mcp
"""

import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main(url: str) -> None:
    headers = {"Authorization": f"Bearer {os.environ['TOKEN']}"} if os.environ.get("TOKEN") else None
    async with streamablehttp_client(url, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            init = await s.initialize()
            print("connected to:", init.serverInfo.name)
            print("tools:", [t.name for t in (await s.list_tools()).tools])
            r = await s.call_tool("estimate_duration", {"metric": "scans_completed", "mde_relative": 0.05,
                                                        "max_weeks": 4})
            out = json.loads(r.content[0].text)
            print(out["summary"])
            for w in out["by_duration"]:
                print(f"  {w['weeks']} wk: {w['users_enrolled']:>7,} users  detectable MDE {w['detectable_mde']:.1%}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000/mcp"))
