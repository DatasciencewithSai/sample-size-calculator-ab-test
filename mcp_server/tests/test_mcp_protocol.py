"""End-to-end over the real MCP protocol: a client launches the server over stdio,
lists tools/resources/prompts and calls tools, exactly as Claude Desktop would."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def _session_run():
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "server.py")], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            init = await s.initialize()
            tools = {t.name: t for t in (await s.list_tools()).tools}
            resources = [str(r.uri) for r in (await s.list_resources()).resources]
            prompts = [p.name for p in (await s.list_prompts()).prompts]
            ok = await s.call_tool("calculate_sample_size",
                                   {"metric_type": "binary", "baseline": 0.05, "mde_relative": 0.05, "power": 0.8})
            dur = await s.call_tool("estimate_duration",
                                    {"metric": "scans_completed", "mde_relative": 0.05, "max_weeks": 3})
            bad = await s.call_tool("get_metric_baseline", {"metric": "conv_rate"})
            method = await s.read_resource("methodology://sample-size")
            return init, tools, resources, prompts, ok, dur, bad, method


def test_stdio_end_to_end():
    init, tools, resources, prompts, ok, dur, bad, method = asyncio.run(_session_run())
    assert init.serverInfo.name == "experiment-design"
    assert set(tools) == {"list_metrics", "get_metric_baseline", "calculate_sample_size",
                          "calculate_mde", "estimate_duration"}
    # the JSON schema the model sees is generated from type hints + Field descriptions
    schema = tools["calculate_sample_size"].inputSchema
    assert schema["properties"]["metric_type"]["enum"] == ["binary", "continuous"]
    assert "power" in schema["properties"]
    assert set(resources) == {"methodology://sample-size", "semantic://metrics"}
    assert set(prompts) == {"plan_experiment", "is_this_test_worth_running"}

    assert not ok.isError
    assert 120_000 < json.loads(ok.content[0].text)["n_control"] < 124_000
    assert not dur.isError
    assert len(json.loads(dur.content[0].text)["by_duration"]) == 3

    # errors come back as tool results the model can read and fix, not crashes
    assert bad.isError and "Did you mean" in bad.content[0].text
    assert "Bonferroni" in method.contents[0].text
