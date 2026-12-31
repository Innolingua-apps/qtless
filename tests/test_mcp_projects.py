"""Projects in the MCP tools."""
import json

import anyio
import pytest

C = 'OPENQASM 3.0; input float t; qubit[1] q; ry(t) q[0];'


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))


def _call(name, args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    async def go():
        try:
            out = await server.call_tool(name, args)
        except ToolError as e:
            return {"error": str(e)}
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    return anyio.run(go)


def test_three_runs_into_a_project_and_summary():
    made = _call("project_create", {"name": "p", "goal": "find ground"})
    assert "error" not in made
    a = _call("run", {"circuit": C, "observable": "Z0", "params": {"t": 0.5}, "project": "p"})
    assert a["run_id"] and a["project"] == "p"
    _call("run", {"circuit": C, "observable": "Z0", "params": {"t": 3.0}, "project": "p"})
    sw = _call("sweep", {"circuit": C, "observable": "Z0", "project": "p",
                         "axes": [{"param": "t", "start": 0, "stop": 3.14159, "points": 5}]})
    assert sw["run_id"]
    _call("project_note", {"name": "p", "text": "is it global?", "kind": "question"})
    s = _call("project_summary", {"name": "p"})
    assert s["goal"] == "find ground" and s["runs"] == 3 and len(s["latest"]) == 3
    best = s["best"][0]
    assert best["observable"] == "Z0" and best["value"] == pytest.approx(-1.0, abs=1e-5)
    assert best["exactness"] == "exact"
    assert [q["text"] for q in s["open_questions"]] == ["is it global?"]
    assert [p["name"] for p in _call("project_list", {})["projects"]] == ["p"]


def test_unknown_project_is_created_and_says_so():
    out = _call("run", {"circuit": C, "observable": "Z0", "params": {"t": 0.1}, "project": "new"})
    assert out["run_id"] and out["project_created"] is True
    assert _call("project_summary", {"name": "new"})["runs"] == 1
    assert "error" in _call("project_summary", {"name": "nope"})


def test_summary_of_200_runs_is_small():
    from qtless import qasm
    from qtless.api import simulate
    from qtless.store import Store

    c = qasm.parse(C)
    s = Store()
    s.create_project("big", "g" * 100)
    for i in range(200):
        r = simulate(c, f"Z0 + {i} Z0", params={"t": i * 0.01}, device="cpu", record=True)
        s.add_to_project("big", r.run_id)
        s.project_note("big", f"q{i} " + "x" * 200, kind="question")
    s.close()
    out = _call("project_summary", {"name": "big"})
    assert out["runs"] == 200 and len(out["latest"]) == 10
    assert len(json.dumps(out)) < 8000
