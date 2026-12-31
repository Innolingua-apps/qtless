"""Recipes accepted as circuits through the MCP tools."""
import json

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from qtless import families, mcp_server, tools
from qtless.recipe import QAOA, RecipeError, graph_of

EDGES = [[0, 1], [1, 2], [2, 3], [3, 0], [0, 2]]
COST = " + ".join(f"Z{a} Z{b}" for a, b in EDGES)
REC = {"recipe": QAOA, "graph": {"n": 4, "edges": EDGES}, "p": 2}
FAM = {"family": "qaoa_maxcut", "edges": EDGES, "layers": 2}
PARAMS = {"gamma1": 0.3, "gamma2": 0.5, "beta1": 0.7, "beta2": 0.2}


def _call(name, args):
    return anyio.run(mcp_server.server.call_tool, name, args)


def _data(out):
    return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)


def test_run_matches_family():
    a = _data(_call("run", {"circuit": REC, "observable": COST, "params": PARAMS, "device": "cpu"}))
    b = _data(_call("run", {"circuit": FAM, "observable": COST, "params": PARAMS, "device": "cpu"}))
    assert a["expectation"] == pytest.approx(b["expectation"], abs=1e-12)


def test_optimize_matches_family():
    args = {"observable": COST, "start": PARAMS, "device": "cpu", "seed": 1}
    a = _data(_call("optimize", {"circuit": REC, **args}))
    b = _data(_call("optimize", {"circuit": FAM, **args}))
    assert a["value"] == pytest.approx(b["value"], abs=1e-9)


def test_bad_recipe_is_recipe_invalid():
    bad = {"recipe": {"recipe": 1, "name": "x", "steps": "no"}, "graph": {"n": 2}, "p": 1}
    with pytest.raises(ToolError, match=r"\[recipe_invalid\]"):
        _call("run", {"circuit": bad, "observable": "Z0"})


def test_unknown_top_level_key_is_refused():
    with pytest.raises(RecipeError) as ei:
        tools.load_circuit({**REC, "layers": 2})
    assert "layers" in ei.value.path
    with pytest.raises(ToolError, match=r"\[recipe_invalid\]"):
        _call("plan", {"circuit": {**REC, "layers": 2}, "observable": "Z0"})


def test_graph_size_is_capped():
    with pytest.raises(RecipeError) as ei:
        graph_of({"n": families.MAX_QUBITS + 1})
    assert ei.value.path == "graph.n"


def test_description_mentions_recipe():
    tools = anyio.run(mcp_server.server.list_tools)
    for t in tools:
        if t.name in {"run", "sweep", "optimize", "plan"}:
            assert "recipe" in t.input_schema["properties"]["circuit"]["description"]
