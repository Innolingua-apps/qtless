"""The MCP server over streamable HTTP, behind a bearer token."""
import json
import os
import socket
import stat
import threading
import time

import anyio
import pytest

pytest.importorskip("mcp")
uvicorn = pytest.importorskip("uvicorn")

from qtless import mcp_server  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setenv("QTLESS_CIRCUIT_ROOT", str(tmp_path))
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(mcp_server.http_app("s3cret"), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    srv.should_exit = True
    t.join(5)


def _call(url, token, tool, args):
    import httpx2
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def go():
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx2.AsyncClient(headers=headers, timeout=60) as http:
            async with streamable_http_client(url, http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as s:
                    await s.initialize()
                    r = await s.call_tool(tool, args)
                    assert not r.is_error, r.content
                    return r.structured_content or json.loads(r.content[0].text)

    return anyio.run(go)


def test_tools_over_http_with_the_token(http_server):
    assert "statevector" in _call(http_server, "s3cret", "info", {})["backends"]
    out = _call(http_server, "s3cret", "run", {"circuit": {"family": "ghz", "n": 3}, "observable": "Z0 Z2"})
    assert out["expectation"] == pytest.approx(1.0) and out["exactness"]["kind"] == "exact"


@pytest.mark.parametrize("header", [None, "Bearer wrong", "s3cret"])
def test_requests_without_the_token_are_refused(http_server, header):
    import httpx2

    headers = {"Accept": "application/json, text/event-stream"} | ({"Authorization": header} if header else {})
    r = httpx2.post(http_server, headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_the_token_file_is_private_and_reused(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.delenv("QTLESS_MCP_TOKEN", raising=False)
    with pytest.raises(FileNotFoundError):
        mcp_server.load_token(create=False)
    token = mcp_server.load_token()
    assert len(token) >= 40 and mcp_server.load_token() == token
    assert stat.S_IMODE(os.stat(tmp_path / "mcp-token").st_mode) == 0o600
    monkeypatch.setenv("QTLESS_MCP_TOKEN", "from-env")
    assert mcp_server.load_token() == "from-env"
    cfg = mcp_server.client_config("100.1.2.3", 8770, "tok")
    assert 'claude mcp add --transport http qtless http://100.1.2.3:8770/mcp --header "Authorization: Bearer tok"' in cfg
    assert json.loads(cfg.split("\n\n", 1)[1])["mcpServers"]["qtless"]["headers"] == {"Authorization": "Bearer tok"}
    with pytest.raises(ValueError):
        mcp_server.http_app("")
