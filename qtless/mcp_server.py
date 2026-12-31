"""qtless as an MCP server: `qtless-mcp` serves tools over stdio for Claude Code.

Needs the `mcp` extra (`uv sync --extra mcp`, pip: `pip install 'qtless[mcp]'`). stdout carries the protocol, so nothing here
may print; diagnostics go to stderr.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from pydantic import ValidationError

from . import __version__
from .tools import INSTRUCTIONS, argument_error, registry


class _Server(MCPServer):
    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as e:  # arguments that fail the schema read like any other tool error
            if isinstance(e, UnexpectedToolError) or not isinstance(e.__cause__, ValidationError):
                raise
            raise ToolError(f"Error executing tool {name}: {argument_error(name, e.__cause__)}") from e.__cause__


server = _Server("qtless", version=__version__, instructions=INSTRUCTIONS)
for _spec in registry.specs():
    server.add_tool(_spec.fn, name=_spec.name, description=_spec.description)


# -- streamable HTTP for remote clients ------------------------------------------------
HTTP_PORT = 8770


def token_path() -> Path:
    from .store import default_home

    return default_home() / "mcp-token"


def load_token(create: bool = True) -> str:
    """QTLESS_MCP_TOKEN, else $QTLESS_HOME/mcp-token (created on first use, mode 0600)."""
    import secrets

    env = os.environ.get("QTLESS_MCP_TOKEN", "").strip()
    if env:
        return env
    p = token_path()
    if p.exists():
        import stat

        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            raise PermissionError(f"[config] {p} can be read by other users, so the token is not used\n"
                                  f"Next: chmod 600 {p}, or delete it and start `qtless-mcp --http` for a new one")
        return p.read_text(encoding="utf-8").strip()
    if not create:
        raise FileNotFoundError(f"no token at {p}; start `qtless-mcp --http` once to create it")
    if not p.parent.exists():
        p.parent.mkdir(mode=0o700, parents=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    return token


class BearerAuth:
    """ASGI middleware: every HTTP request needs `Authorization: Bearer <token>`. The SDK's own
    auth is OAuth, which a single person's tailnet does not need."""

    def __init__(self, app, token: str):
        import hmac

        self.app, self._ok = app, (lambda got: hmac.compare_digest(got.encode(), f"Bearer {token}".encode()))

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            if not self._ok(got):
                body = b'{"error": "unauthorized: send Authorization: Bearer <token> (qtless-mcp --show-config)"}'
                await send({"type": "http.response.start", "status": 401, "headers": [
                    (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer"),
                    (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def http_app(token: str, host: str = "127.0.0.1"):
    """The streamable-HTTP app at /mcp behind the bearer check."""
    if not token:
        raise ValueError("the HTTP transport needs a token")
    return BearerAuth(server.streamable_http_app(host=host), token)


def client_config(host: str, port: int, token: str) -> str:
    url = f"http://{host}:{port}/mcp"
    return (f"claude mcp add --transport http qtless {url} --header \"Authorization: Bearer {token}\"\n\n"
            + json.dumps({"mcpServers": {"qtless": {"type": "http", "url": url,
                                                    "headers": {"Authorization": f"Bearer {token}"}}}}, indent=2))


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="qtless-mcp", description="The qtless MCP server: stdio by "
                                 "default, or streamable HTTP with a bearer token for other machines.")
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP at http://HOST:PORT/mcp")
    ap.add_argument("--host", default="127.0.0.1", help="e.g. this machine's tailnet address (tailscale ip -4)")
    ap.add_argument("--port", type=int, default=HTTP_PORT)
    ap.add_argument("--show-config", action="store_true",
                    help="print the `claude mcp add` command and .mcp.json entry for --host/--port, then exit")
    args = ap.parse_args(argv)
    if args.show_config:
        print(client_config(args.host, args.port, load_token(create=False)))
        return
    if not args.http:
        server.run("stdio")
        return
    import uvicorn

    token = load_token()
    where = "QTLESS_MCP_TOKEN" if os.environ.get("QTLESS_MCP_TOKEN") else token_path()
    print(f"qtless MCP over HTTP at http://{args.host}:{args.port}/mcp (token: {where}; client setup: "
          f"qtless-mcp --show-config --host {args.host} --port {args.port})", file=sys.stderr)
    uvicorn.run(http_app(token, args.host), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
