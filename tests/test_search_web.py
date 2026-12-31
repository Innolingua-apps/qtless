"""The search web API: /api/search/* wraps the search-run MCP tools one to one, for the IDE's
Search view; refused like /api/ai/* to anything but this machine and its tailnet."""
import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from qtless import search, server, store
from qtless.recipe import QAOA

MA = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}
TINY = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 6]}, "held_out": 0.5}


@pytest.fixture
def port(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(tmp_path / "ai.toml"))
    monkeypatch.delenv("QTLESS_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")  # search_start checks a key
    from qtless import suites

    suites.create(store.Store(), TINY)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def _req(port, method, path, body=None, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        hdrs = {"Content-Type": "application/json", **(headers or {})}
        data = raw if raw is not None else (json.dumps(body or {}).encode() if method == "POST" else None)
        conn.request(method, path, data, hdrs)
        r = conn.getresponse()
        return r.status, json.loads(r.read() or b"null")
    finally:
        conn.close()


def test_start_status_runs_and_stop(port):
    st, run = _req(port, "POST", "/api/search/start", {"project": "p", "suite": "tiny", "max_rounds": 2})
    assert st == 200 and run["status"] == "queued" and run["max_rounds"] == 2
    st, out = _req(port, "POST", "/api/search/status", {"run": run["id"]})
    assert st == 200 and out["id"] == run["id"] and "caps_left" in out and out["to_review"] == 0
    assert [r["id"] for r in _req(port, "GET", "/api/search/runs")[1]["runs"]] == [run["id"]]
    assert [r["id"] for r in _req(port, "GET", "/api/search/runs?project=p")[1]["runs"]] == [run["id"]]
    assert _req(port, "GET", "/api/search/runs?project=other")[1]["runs"] == []
    st, out = _req(port, "POST", "/api/search/stop", {"run": run["id"]})
    assert st == 200 and out["status"] == "stopped"


def test_review_list_accept_and_overturn(port):
    from qtless import evaluate

    _, run = _req(port, "POST", "/api/search/start", {"project": "p", "suite": "tiny"})
    s = store.Store()
    s.claim_search_run(run["id"])
    for name, verdict in (("a", "keep"), ("b", "discard")):
        recipe = QAOA if name == "a" else MA
        search.add_candidate(s, "p", name, recipe, rationale="r", search_run=run["id"])
        ev = evaluate.evaluate(s, recipe, "tiny", 1, "dev")["id"]
        search.decide(s, "p", name, verdict, "because", [ev], search_run=run["id"])
    st, out = _req(port, "POST", "/api/search/review", {"run": run["id"]})
    assert st == 200 and [d["candidate"] for d in out["decisions"]] == ["b", "a"] and out["to_review"] == 2
    b, a = out["decisions"]
    st, out = _req(port, "POST", "/api/search/review", {"run": run["id"], "decision": a["id"], "action": "accept"})
    assert st == 200 and out["to_review"] == 1 and out["decision"]["reviewed"]["by"] == "ide"
    st, out = _req(port, "POST", "/api/search/review",
                   {"run": run["id"], "decision": b["id"], "action": "overturn", "reason": "keep it"})
    assert st == 200 and out["decision"]["verdict"] == "keep" and out["to_review"] == 0
    assert out["decision"]["author"] == "human"
    _, out = _req(port, "POST", "/api/search/review", {"run": run["id"]})
    assert {d["id"]: d["reviewed"]["by"] for d in out["decisions"] if d["reviewed"]} == {a["id"]: "ide", b["id"]: "ide"}


def test_a_tool_error_is_400_with_its_text(port):
    st, out = _req(port, "POST", "/api/search/start", {"project": "p", "suite": "tiny", "p": 0})
    assert st == 400 and out["error"].startswith("[search_invalid] ") and "\nNext: " in out["error"]
    st, out = _req(port, "POST", "/api/search/status", {"run": "nope"})
    assert st == 400 and "nope" in out["error"]
    st, out = _req(port, "POST", "/api/search/start", {"project": "p", "suite": "tiny", "bogus": 1})
    assert st == 400 and "bogus" in out["error"]


def test_a_form_post_from_another_site_is_refused(port):
    st, _ = _req(port, "POST", "/api/search/start", headers={"Content-Type": "application/x-www-form-urlencoded"},
                 raw=b"project=p")
    assert st == 415
    assert store.Store().search_runs() == []


def test_a_proxied_request_without_a_tailnet_identity_is_refused(port):
    st, out = _req(port, "GET", "/api/search/runs", headers={"X-Forwarded-For": "203.0.113.9"})
    assert st == 403


def test_a_bug_inside_a_tool_is_a_500_not_a_bad_request(port, monkeypatch):
    """Only arguments the tool does not take (or lacks) are the request's fault."""
    from qtless import tools

    def broken(run=None, project=None):
        raise TypeError("unsupported operand type(s) for -: 'NoneType' and 'float'")

    monkeypatch.setattr(tools, "search_status", broken)
    status, _ = _req(port, "POST", "/api/search/status", {"run": "x"})
    assert status == 500
    status, out = _req(port, "POST", "/api/search/stop", {})
    assert status == 400 and "run" in out["error"]


@pytest.mark.parametrize("run", [["a"], {"id": "x"}, 5, True])
def test_a_run_that_is_not_a_string_is_a_400(port, run):
    for path in ("status", "stop", "review"):
        st, out = _req(port, "POST", f"/api/search/{path}", {"run": run})
        assert st == 400 and "[invalid_request]" in out["error"] and "run" in out["error"], (path, out)


@pytest.mark.parametrize("field,value", [("project", ""), ("project", "  "), ("goal", ""), ("goal", " ")])
def test_start_refuses_an_empty_project_or_goal(port, field, value):
    body = {"project": "p", "goal": "g", "suite": "tiny"} | {field: value}
    st, out = _req(port, "POST", "/api/search/start", body)
    assert st == 400 and field in out["error"]
    assert _req(port, "GET", "/api/search/runs")[1]["runs"] == []
