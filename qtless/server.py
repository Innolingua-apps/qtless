"""Qtless web app: python -m qtless.server [--host 0.0.0.0] [--port 8000] [--device auto]

Standard library only (no web framework to install on the GPU box). Serves the
single-page UI from qtless/web and a small JSON API:

  GET  /api/info                      engine, device, gate list, device profiles
  GET  /api/examples                  example circuits and their knobs
  GET  /api/tutorials                 the tutorial notebooks by chapter (files under /tutorials/)
  POST /api/example   {id, knobs}     -> {qasm, observable, shots}
  POST /api/parse     {qasm}          -> circuit summary + ops for the diagram, each with its source line
  POST /api/plan      {qasm, observable, shots, device, max_bond}
  POST /api/run       {... , params, min_coeff, depolarizing, seed, record, project, job}
                      record/project (writing the store) only from where /api/runs answers
  POST /api/sweep     {..., param, start, stop, points, params, record, project, job}
  POST /api/cancel    {job}           -> {cancelled: bool}: stops the run or sweep sent with that job
                                         id; it then answers 409 {error, stopped: true, run_id}

Chat (this machine and tailnet peers only, whatever --host says; the web app has no login):

  POST /api/chat/new     {project, model}  -> {id, project}
  POST /api/chat/send    {id?, message, model?, project?, editor?, attachments?} -> text/event-stream of chat
                                            events (qtless/chat.py); without an id the message
                                            starts a saved chat, announced first as
                                            {"type": "chat", id, title, project};
                                            editor: the circuit editor's QASM
                                            notebook: the IDE's notebook snapshot
                                            proposals: what became of notebook proposals
  GET  /api/chat/list                      -> {chats: [{id, title, project, model, created_at, updated_at}]}
  POST /api/chat/history {id}              -> {chat, turns: [{turn, message, created_at, events}], running}
  POST /api/chat/attach  {id}              -> text/event-stream: the running turn's events from its start
                                             ; 409 when the chat has no turn in this server
  POST /api/chat/rename  {id, title}       -> {id, title}
  POST /api/chat/delete  {id}              -> {deleted: id} (its project and runs stay)
  POST /api/chat/cancel  {id}              -> {cancelled: "job" | "turn" | "nothing"}
  GET  /api/chat/projects                  -> {projects: [{name, goal, runs, created_at}]}
  POST /api/chat/project {name}            -> the project summary (as the MCP tool project_summary)
  POST /api/chat/qasm    {circuit}         -> {qasm, num_qubits}: a tool call's circuit (QASM, JSON
                                            ops, {path} under the store, {family}) as editor QASM
  POST /api/chat/data    {run_id}          -> a stored run's data for plotting, read from the store so
                                              large arrays never pass through the model;
                                              {evaluations: [ids]} -> one ratio-by-size series each
  GET  /api/ai/spend                       -> {today, month, unknown, caps: {daily, monthly},
                                              config_error, by_day, by_model, by_chat}: dollars
                                              by the server's local day and month;
                                              ?totals=1 leaves out the tables (the status bar)

The routes live in qtless/web_routes, one module per concern; each Route says who may call it
(see web_routes/route.py). qtless/httpsec.py holds the two rules: the Host check (DNS rebinding)
and the chat's network rule (this machine and the tailnet).

Internal: not part of the public surface (see qtless/__init__.py); it may change between versions.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, httpsec
from .device import get_device
from .planner import fmt_bytes
from .web_routes import WEB, ApiError, ai, chat, clean, json_default, runs, search, sim, workspace

MAX_BODY = 20 * 2**20
ROUTES = {**sim.ROUTES, **chat.ROUTES, **ai.ROUTES, **runs.ROUTES, **workspace.ROUTES, **search.ROUTES}
PAGES = {"/": "ide.html", "": "ide.html", "/ide": "ide.html"}  # served without the .html suffix; the IDE is the main page
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2",
                ".ipynb": "application/x-ipynb+json", ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    """One request: the host rule, then the route's own rules (private, JSON only), then its
    function; GET paths without a route are static files under web/."""
    server_version = f"Qtless/{__version__}"

    def log_message(self, fmt, *args):  # quieter default logging
        if not self.path.startswith(("/api/plan", "/api/parse")):
            super().log_message(fmt, *args)

    def _send(self, status, payload: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, status, obj):
        self._send(status, json.dumps(obj, allow_nan=False, default=json_default).encode(), "application/json")

    def _loopback(self) -> bool:
        host = self.client_address[0]
        return host == "::1" or host.startswith("127.") or host.startswith("::ffff:127.")

    def _tailnet(self) -> bool:
        """A tailnet peer talking to this server's own tailnet address (--host 100.x.y.z): both
        ends in Tailscale's ranges, so the request came in on the tailscale interface."""
        try:
            local = self.connection.getsockname()[0]
        except (AttributeError, OSError):
            return False
        return httpsec.in_tailnet(self.client_address[0]) and httpsec.in_tailnet(local)

    def _chat_refusal(self) -> str | None:
        return httpsec.chat_refusal(self.headers, loopback=self._loopback(), tailnet=self._tailnet())

    def _host_refusal(self) -> str | None:
        return httpsec.host_refusal(self.headers.get("Host"))

    def _json_request(self) -> bool:
        return (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() == "application/json"

    def _handle(self, method):
        path = self.path.split("?", 1)[0]
        refused = self._host_refusal()
        if refused:
            return self.send_json(403, {"error": refused})
        route = ROUTES.get((method, path))
        if route is None:
            if method == "GET":
                return self._static(path)
            return self.send_json(404, {"error": "not found"})
        if route.private is True:
            refused = self._chat_refusal()
            if refused:
                return self.send_json(403, {"error": refused.replace("the chat is", "this is")})
        if route.json_only and not self._json_request():
            return self.send_json(415, {"error": route.json_only})
        body = {}
        if method == "GET":  # a GET's query parameters, as strings
            body = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self.send_json(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self.send_json(400, {"error": "invalid JSON"})
        if callable(route.private):  # private for some bodies: the route says which, and why
            refused = self._chat_refusal()
            if refused and (error := route.private(body, refused)):
                return self.send_json(403, {"error": error})
        if route.raw:
            return route.fn(self, body)
        try:
            self.send_json(200, clean(route.fn(body)))
        except ApiError as e:
            self.send_json(e.status, {"error": str(e), "line": e.line, **e.extra})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.send_json(500, {"error": f"{type(e).__name__}: {e}"})

    def _static(self, path):
        rel = PAGES.get(path, path.lstrip("/"))
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self.send_json(404, {"error": "not found"})
        self._send(200, f.read_bytes(), STATIC_TYPES.get(f.suffix, "application/octet-stream"))

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def _warm_chat():
    """Imports the chat's agent loop and tools (about a second) before the first message, so a
    new chat answers at once and its Stop is not lost."""
    try:
        from . import chat  # noqa: F401
    except ImportError:  # no mcp or ai extra: the chat routes say so when used
        pass


def _start_worker() -> threading.Thread | None:
    """The search run worker: runs queued search runs and resumes those this process
    left running. None without the ai extra."""
    try:
        from . import searchrun, tools
    except ImportError:
        return None
    t = threading.Thread(target=searchrun.Worker().serve, args=(threading.Event(),),
                         name="search-worker", daemon=True)
    t.start()
    tools.WORKER_HERE = True  # search_start checks the provider key here, where the runs use it
    return t


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m qtless.server")
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to reach it from another machine on your network")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--device", default="auto", help="auto, cpu, gpu, or a profile such as gb10")
    ap.add_argument("--workspace", default=os.environ.get("QTLESS_WORKSPACE") or workspace.DEFAULT_WORKSPACE,
                    help="the folder the IDE opens and saves files in (created if missing)")
    args = ap.parse_args(argv)
    sim.DEFAULT_DEVICE = args.device
    ws = workspace.use(args.workspace)
    from .store import Store

    with Store() as s:  # QTLESS_RETENTION_DAYS: stored files older than that go now; run rows always stay
        if n := s.prune():
            print(f"pruned {n} stored file(s) older than {s.retention_days:g} days (QTLESS_RETENTION_DAYS)")
    dev = get_device(args.device)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    threading.Thread(target=_warm_chat, daemon=True).start()
    _start_worker()
    print(f"Qtless {__version__} on {dev.name} ({fmt_bytes(dev.memory_bytes)}): http://{args.host}:{args.port}"
          f"; workspace {ws.root}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
