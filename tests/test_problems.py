"""Named observables and problem definitions."""
import json

import anyio
import pytest

from qtless import problems
from qtless.pauli import PauliSum

EDGES = [[0, 1], [1, 2], [2, 3], [3, 0], [0, 2]]
COST = " + ".join(f"Z{a} Z{b}" for a, b in EDGES)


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


def _terms(o):
    return sorted((round(c, 12), tuple(sorted(p.items()))) for c, p in PauliSum.parse(o).terms)


def test_spec_kinds():
    assert _terms(problems.observable({"maxcut": EDGES})) == _terms(COST)
    m = problems.observable({"magnetization": 4})
    assert len(m.terms) == 4 and all(c == pytest.approx(0.25) for c, _ in m.terms)
    h = problems.observable({"ising": {"edges": [[0, 1], [1, 2]], "J": 1.0, "h": 0.5}})
    assert _terms(h) == _terms("-1 Z0 Z1 - 1 Z1 Z2 - 0.5 X0 - 0.5 X1 - 0.5 X2")
    with pytest.raises(ValueError):
        problems.observable({"bogus": 1})
    with pytest.raises(ValueError):
        problems.observable({"maxcut": [[0]]})


def test_text_roundtrip():
    h = problems.observable({"ising": {"edges": [[0, 1]], "J": 0.3, "h": 1e-5}})
    assert _terms(problems.to_text(h)) == _terms(h)


def test_define_and_use_by_name():
    qaoa = {"family": "qaoa_maxcut", "edges": EDGES, "layers": 1}
    p = {"gamma": 0.4, "beta": 0.3}
    _call("project_create", {"name": "p"})
    d = _call("problem_define", {"project": "p", "name": "cost", "spec": {"maxcut": EDGES}})
    assert "error" not in d
    plain = _call("run", {"circuit": qaoa, "observable": COST, "params": p, "device": "cpu"})
    named = _call("run", {"circuit": qaoa, "observable": {"problem": "cost"}, "params": p,
                          "device": "cpu", "project": "p"})
    assert "error" not in named, named
    assert named["expectation"] == pytest.approx(plain["expectation"])
    explicit = _call("run", {"circuit": qaoa, "observable": {"problem": "cost", "project": "p"}, "params": p,
                             "device": "cpu"})
    assert explicit["expectation"] == pytest.approx(plain["expectation"])
    inline = _call("run", {"circuit": qaoa, "observable": {"maxcut": EDGES}, "params": p, "device": "cpu"})
    assert inline["expectation"] == pytest.approx(plain["expectation"])
    listed = _call("problem_list", {"project": "p"})
    assert [x["name"] for x in listed["problems"]] == ["cost"]


def test_unknown_names():
    _call("project_create", {"name": "p"})
    _call("problem_define", {"project": "p", "name": "cost", "spec": {"magnetization": 2}})
    c = {"family": "ghz", "n": 3}
    out = _call("run", {"circuit": c, "observable": {"problem": "nope", "project": "p"}})
    assert "nope" in out["error"] and "cost" in out["error"]
    out = _call("run", {"circuit": c, "observable": {"problem": "cost"}})
    assert "project" in out["error"]
    out = _call("run", {"circuit": c, "observable": {"problem": "cost", "project": "zz"}})
    assert "zz" in out["error"]
    out = _call("problem_define", {"project": "p", "name": "x", "spec": {"bogus": 1}})
    assert "error" in out
