"""The chat routes, /api/chat/*: saved chats and their turns (qtless.chat), the event stream of a
running turn, and the chat's views into the store (projects, a tool call's circuit as editor QASM,
a run's data for plotting). All private: the chat runs Claude as this machine's user."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .. import fmt, qasm
from ..errors import parse_error
from ..tools.circuits import CircuitError, load_circuit
from .route import ApiError, Route, clean, json_default

_chats = None


def chats():
    global _chats
    if _chats is None:
        from ..chat import Chats

        _chats = Chats()
    return _chats


def _conversation(body):
    try:
        return chats().get(str(body.get("id", "")))
    except KeyError as e:
        raise ApiError(str(e.args[0]), 404) from None


def api_chat_new(body):
    try:
        project = str(body.get("project", "")).strip()
        c = chats().new(project or None, str(body.get("model") or "") or None, title=body.get("title") or project)
    except ValueError as e:
        raise ApiError(str(e)) from None
    return {"id": c.id, "project": c.project}


def api_chat_list(_body):
    return {"chats": chats().list()}


def api_chat_history(body):
    try:
        return chats().history(str(body.get("id", "")))
    except KeyError as e:
        raise ApiError(str(e.args[0]), 404) from None


def api_chat_rename(body):
    try:
        return chats().rename(str(body.get("id", "")), str(body.get("title", "")))
    except KeyError as e:
        raise ApiError(str(e.args[0]), 404) from None
    except ValueError as e:
        raise ApiError(str(e)) from None


def api_chat_delete(body):
    cid = str(body.get("id", ""))
    try:
        chats().delete(cid)
    except KeyError as e:
        raise ApiError(str(e.args[0]), 404) from None
    except ValueError as e:
        raise ApiError(str(e), 409) from None
    return {"deleted": cid}


def api_chat_cancel(body):
    return {"cancelled": _conversation(body).cancel()}


def api_chat_projects(_body):
    from ..store import Store

    with Store(chats().home) as s:
        return {"projects": s.projects()}


def api_chat_project(body):
    """The MCP tool's summary; it reads QTLESS_HOME, which is the conversations' store too."""
    from mcp.server.mcpserver.exceptions import ToolError

    from ..tools import project_summary

    try:
        return project_summary(str(body.get("name", "")))
    except ToolError as e:
        code, msg, _ = parse_error(str(e))
        raise ApiError(f"[{code}] {msg}" if code else msg, 404) from None


QASM_MAX_CHARS = 2_000_000


def api_chat_qasm(body):
    circuit = body.get("circuit")
    if isinstance(circuit, str):
        return {"qasm": circuit, "num_qubits": None}
    try:
        c = load_circuit(circuit, root=Path(chats().home).resolve())
    except CircuitError as e:
        raise ApiError(str(e)) from None
    text = qasm.dumps(c)
    if len(text) > QASM_MAX_CHARS:
        raise ApiError(f"the circuit is {len(text)} characters of QASM, too large for the editor", 413)
    return {"qasm": text, "num_qubits": c.num_qubits}


DATA_MAX_POINTS = 250_000
DATA_MAX_COUNTS = 256


def _evaluation_views(ids):
    """One view: for each evaluation id, its per-instance ratio against graph size."""
    from ..store import Store

    with Store(chats().home) as s:
        series = []
        for eid in ids:
            e = s.evaluation(str(eid))
            if e is None:
                raise ApiError(f"no evaluation {eid!r}", 404)
            pts = sorted(({"idx": r["idx"], "n": r["n"], "ratio": r["ratio"]} for r in e["results"]),
                         key=lambda q: (q["n"], q["idx"]))
            series.append({"id": e["id"], "recipe": e["recipe"], "points": pts})
        return {"views": [{"kind": "evaluations", "series": series}]}


def api_chat_data(body):
    """{"views": [...]} for a stored run: a sweep's values (1-D line or 2-D heatmap), the
    optimiser's value history, and/or the sample counts (most frequent first)."""
    from ..store import Store

    if body.get("evaluations"):
        return _evaluation_views(body["evaluations"])
    rid = str(body.get("run_id", ""))
    with Store(chats().home) as s:
        try:
            res = s.result(rid)
        except KeyError as e:
            raise ApiError(str(e.args[0]), 404) from None
        names = {f["name"] for f in s.files(rid)}
        views = []
        sweep = (res.get("info") or {}).get("sweep")
        if sweep and "sweep_values" in names:
            vals = np.asarray(s.load_array(rid, "sweep_values"), dtype=float)
            if vals.size > DATA_MAX_POINTS:
                raise ApiError(f"the sweep has {vals.size} values, more than {DATA_MAX_POINTS} to plot", 413)
            views.append({"kind": "sweep", "axes": sweep["axes"], "values": vals.tolist(), "min": sweep.get("min"),
                          "max": sweep.get("max")})
        if "optimizer_history" in names:
            views.append({"kind": "history", "values": s.load_array(rid, "optimizer_history").tolist()})
        if res.get("counts"):
            views.append({"kind": "counts", **fmt.counts(res["counts"], DATA_MAX_COUNTS)})
        return {"run_id": rid, "views": views}


def stream(h, body):
    """POST /api/chat/send: server-sent events for one chat turn; without an id the message starts
    a new chat. The turn runs in its own thread: this request follows it, and a page that goes away
    leaves it running for /api/chat/attach."""
    message = str(body.get("message", "")).strip()
    if not message:
        return h.send_json(400, {"error": "empty message"})
    created = None
    try:
        from ..chat import check_attachments

        files = body.get("attachments")  # checked before a chat is created for them
        files = None if files is None else check_attachments(files)
        if body.get("id"):
            conv = _conversation(body)
            if conv.lock.locked():  # refused before the stream, so a page cannot take it for the running turn
                return h.send_json(409, {"error": "a turn is already running in this conversation"})
        else:
            conv = chats().new(body.get("project") or None, str(body.get("model") or "") or None,
                               first_message=message)
            created = {"type": "chat", "id": conv.id, "title": conv.title, "project": conv.project}
        editor = body.get("editor")
        # replace: a retry or an edit of the last turn
        notebook = body.get("notebook")  # the IDE's notebook snapshot
        live = conv.start(message, editor if isinstance(editor, str) else None,
                          replace=bool(body.get("replace")) and not created, attachments=files,
                          notebook=notebook if isinstance(notebook, dict) else None,
                          reports=body.get("proposals") if isinstance(body.get("proposals"), list) else None,
                          model=None if created else str(body.get("model") or "") or None)
    except ApiError as e:
        return h.send_json(e.status, {"error": str(e)})
    except ValueError as e:
        return h.send_json(400, {"error": str(e)})
    _follow(h, live, created)


def attach(h, body):
    """POST /api/chat/attach: the running (or just ended) turn's events from its start, for a page
    that reopened the chat while it ran."""
    try:
        conv = _conversation(body)
    except ApiError as e:
        return h.send_json(e.status, {"error": str(e)})
    if conv.live is None:
        return h.send_json(409, {"error": "no turn is running in this conversation"})
    _follow(h, conv.live)


def _follow(h, live, first=None):
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream")
    h.send_header("Cache-Control", "no-store")
    h.send_header("Connection", "close")
    h.end_headers()
    try:
        if first:
            h.wfile.write(f"data: {json.dumps(first)}\n\n".encode())
            h.wfile.flush()
        for ev in live.follow():
            h.wfile.write(f"data: {json.dumps(clean(ev), default=json_default)}\n\n".encode())
            h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError):
        pass  # the page went away; the turn goes on (Stop is /api/chat/cancel)
    h.close_connection = True


ROUTES = {
    ("POST", "/api/chat/new"): Route(api_chat_new, private=True),
    ("POST", "/api/chat/send"): Route(stream, private=True, raw=True),
    ("POST", "/api/chat/attach"): Route(attach, private=True, raw=True),
    ("GET", "/api/chat/list"): Route(api_chat_list, private=True),
    ("POST", "/api/chat/history"): Route(api_chat_history, private=True),
    ("POST", "/api/chat/rename"): Route(api_chat_rename, private=True),
    ("POST", "/api/chat/delete"): Route(api_chat_delete, private=True),
    ("POST", "/api/chat/cancel"): Route(api_chat_cancel, private=True),
    ("GET", "/api/chat/projects"): Route(api_chat_projects, private=True),
    ("POST", "/api/chat/project"): Route(api_chat_project, private=True),
    ("POST", "/api/chat/qasm"): Route(api_chat_qasm, private=True),
    ("POST", "/api/chat/data"): Route(api_chat_data, private=True),
}
