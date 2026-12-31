"""The qtless MCP server answers `info` in process and over stdio."""
import json
import shutil
import sys
from pathlib import Path

import anyio
import pytest

pytest.importorskip("mcp")

import qtless  # noqa: E402

KEYS = {"qtless", "device", "budget", "backends"}


def _payload(result):
    assert not result.is_error
    return json.loads(result.content[0].text) if result.structured_content is None else result.structured_content


def test_info_in_process():
    from qtless.mcp_server import server

    async def go():
        tools = {t.name for t in await server.list_tools()}
        assert "info" in tools
        return await server.call_tool("info", {})

    out = anyio.run(go)
    data = out if isinstance(out, dict) else _payload(out)
    assert KEYS <= set(data)
    assert data["qtless"] == qtless.__version__
    assert "statevector" in data["backends"] and "pauliprop" in data["backends"]


@pytest.mark.slow
@pytest.mark.needs_mcp_script
def test_info_over_stdio():
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    exe = shutil.which("qtless-mcp", path=str(Path(sys.executable).parent))
    assert exe

    async def go():
        async with stdio_client(StdioServerParameters(command=exe)) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return _payload(await s.call_tool("info", {}))

    data = anyio.run(go)
    assert KEYS <= set(data) and data["qtless"] == qtless.__version__
