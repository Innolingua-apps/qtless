"""The chat's data behind the evaluate card and the leaderboard table, and the prompt."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import anyio
import pytest

from qtless import chat, server, web_routes
from qtless.chat import Chats

SPEC = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 7]}, "held_out": 0.25}
FAST = {"restarts": 0, "max_iter": 20}


def _post(base, path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req)


def test_system_prompt_names_the_search_tools_and_the_like_with_like_rule():
    for tool in ("candidate_add", "evaluate", "leaderboard"):
        assert tool in chat.SYSTEM
    low = chat.SYSTEM.lower()
    assert "same suite" in low and "split" in low and "protocol" in low


def test_data_endpoint_returns_ratio_against_size_for_evaluations(tmp_path, monkeypatch):
    from qtless.mcp_server import server as mcp

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(tmp_path))

    def call(name, args):
        out = anyio.run(mcp.call_tool, name, args)
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    call("project_create", {"name": "mc", "goal": "g"})
    from qtless.recipe import QAOA
    call("candidate_add", {"project": "mc", "name": "qaoa", "recipe": QAOA, "rationale": "b", "author": "human"})
    call("suite_create", {"spec": SPEC})
    ev = call("evaluate", {"project": "mc", "candidate": "qaoa", "suite": "tiny", "p": 1, "protocol": FAST,
                           "device": "cpu"})
    ids = [ev["evaluation"]["id"], ev["reference"]["id"]]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        (v,) = json.load(_post(base, "/api/chat/data", {"evaluations": ids}))["views"]
        assert v["kind"] == "evaluations" and [s["id"] for s in v["series"]] == ids
        pts = v["series"][0]["points"]
        assert [p["n"] for p in pts] == [4, 5, 6] and all(0 < p["ratio"] <= 1.0001 for p in pts)
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/chat/data", {"evaluations": ["nope"]})
        assert err.value.code == 404
    finally:
        srv.shutdown()
