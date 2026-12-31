"""The algorithm-search tools through the MCP server."""
import json

import anyio
import pytest

from qtless.recipe import QAOA

SPEC = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 7]}, "held_out": 0.25}
FAST = {"restarts": 0, "max_iter": 30}
MA = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}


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


def _err(out, code):
    assert "error" in out, out
    assert f"[{code}] " in out["error"] and "\nNext: " in out["error"], out["error"]
    return out["error"]


def test_recipe_validate_on_the_default_ring_and_a_given_graph():
    out = _call("recipe_validate", {"recipe": QAOA})
    assert out["id"] and out["canonical"]["layer"] and out["parameters"] == ["gamma1", "beta1"]
    assert out["graph"] == "ring of 6" and out["circuit"]["num_qubits"] == 6
    assert out["circuit"]["two_qubit_gates"] == 6
    out = _call("recipe_validate", {"recipe": MA, "graph": {"n": 3, "edges": [[0, 1], [1, 2]]}, "p": 2})
    assert out["circuit"]["num_qubits"] == 3 and len(out["parameters"]) == 6
    assert "layer[0]" in _err(_call("recipe_validate", {"recipe": {"recipe": 1, "layer": [{}]}}),
                                     "recipe_invalid")


def test_suites_create_list_get():
    made = _call("suite_create", {"spec": SPEC})
    assert made["name"] == "tiny" and made["instances"] == 4 and made["held_out"] == 1
    assert _call("suite_create", {"spec": SPEC})["id"] == made["id"]  # idempotent
    names = [s["name"] for s in _call("suite_list", {})["suites"]]
    assert "tiny" in names and "3reg-small" in names and "3reg-medium" in names
    got = _call("suite_get", {"name": "tiny"})
    assert [x["n"] for x in got["instances"]] == [4, 5, 6, 7]
    assert got["instances"][0]["edges"] == 4 and got["instances"][0]["optimum"] == 4
    assert {x["split"] for x in got["instances"]} == {"dev", "held_out"}
    _err(_call("suite_get", {"name": "nope"}), "suite_invalid")
    _err(_call("suite_create", {"spec": {**SPEC, "graphs": {"kind": "star"}}}), "suite_invalid")


def test_candidates_evaluate_leaderboard_decide():
    _call("project_create", {"name": "mc", "goal": "beat QAOA"})
    a = _call("candidate_add", {"project": "mc", "name": "qaoa", "recipe": QAOA, "rationale": "baseline",
                                "author": "human"})
    assert a["status"] == "proposed" and a["author"] == "human"
    b = _call("candidate_add", {"project": "mc", "name": "ma", "recipe": MA, "parent": "qaoa",
                                "rationale": "an angle per edge"})
    assert b["diff"] == ["layer[0].angle"]
    _err(_call("candidate_add", {"project": "mc", "name": "ma", "recipe": MA, "rationale": "r"}), "search_invalid")
    _err(_call("candidate_add", {"project": "mc", "name": "x", "recipe": {"recipe": 1}, "rationale": "r"}),
         "recipe_invalid")

    _call("suite_create", {"spec": SPEC})
    ev = _call("evaluate", {"project": "mc", "candidate": "ma", "suite": "tiny", "p": 1, "protocol": FAST,
                            "device": "cpu"})
    assert ev["evaluation"]["status"] == "complete" and ev["evaluation"]["summary"]["instances"] == 3
    assert ev["reference"]["summary"]["instances"] == 3 and set(ev["comparison"]) >= {"mean_d", "se", "wins"}
    assert ev["evaluation"]["summary"]["by_n"] and ev["reference"]["summary"]["by_n"]
    tied = ev["comparison"]["ties"] == ev["comparison"]["instances"]  # MA on rings ties QAOA by symmetry
    assert ev["equivalent_to_reference"] is tied and ("note" in ev) is tied
    same = _call("evaluate", {"project": "mc", "candidate": "qaoa", "suite": "tiny", "p": 1, "protocol": FAST,
                              "device": "cpu"})
    assert same["equivalent_to_reference"] is False  # the reference itself is not flagged
    again = _call("evaluate", {"project": "mc", "candidate": "ma", "suite": "tiny", "p": 1, "protocol": FAST,
                               "device": "cpu"})
    assert again["evaluation"]["cached"] and again["evaluation"]["id"] == ev["evaluation"]["id"]
    _err(_call("evaluate", {"project": "mc", "candidate": "ma", "suite": "tiny", "p": 1,
                            "protocol": {"restarts": -1}}), "evaluation_invalid")
    _err(_call("evaluate", {"project": "mc", "candidate": "nope", "suite": "tiny", "p": 1}), "search_invalid")

    t = _call("leaderboard", {"project": "mc", "suite": "tiny", "p": 1, "protocol": FAST})
    assert {r["name"] for r in t["rows"]} == {"qaoa", "ma"} and t["reference"] == "qaoa"
    _err(_call("leaderboard", {"project": "mc", "suite": "tiny", "p": 1, "split": "test"}), "search_invalid")

    d = _call("candidate_decide", {"project": "mc", "candidate": "ma", "verdict": "discard", "reason": "no gain yet",
                                   "evidence": [ev["evaluation"]["id"]]})
    assert d["decision"]["verdict"] == "discard" and d["suggested"]["verdict"] in ("keep", "discard", "undecided")
    _err(_call("candidate_decide", {"project": "mc", "candidate": "ma", "verdict": "keep", "reason": "r",
                                    "evidence": ["nope"]}), "search_invalid")
    assert _call("project_summary", {"name": "mc"})["candidates"]["undecided"] == [
        {"name": "qaoa", "parent": None, "rationale": "baseline"}]


def test_the_server_instructions_describe_the_search_flow():
    from qtless.mcp_server import server

    text = server.instructions
    for tool in ("candidate_add", "evaluate", "leaderboard", "candidate_decide"):
        assert tool in text


def test_recipe_help_serves_the_grammar():
    """The recipe grammar is reachable from the tools, and the descriptions point at it."""
    from qtless.mcp_server import server

    out = _call("recipe_help", {})
    assert "{l}" in out["grammar"] and "{e}" in out["grammar"] and "2*w*gamma{l}" in out["grammar"]
    assert out["schema"]["properties"]["layer"]
    assert "recipe_help" in server.instructions
    from qtless.recipe import RecipeError, validate

    with pytest.raises(RecipeError) as ei:
        validate("not a recipe")
    assert "recipe_help" in ei.value.hint


def test_recipe_validate_warns_when_the_recipe_can_write_the_cut_into_its_parameters():
    final_ry = {**MA, "final": [{"gate": "ry", "on": "nodes", "angle": "theta{v}"}]}
    out = _call("recipe_validate", {"recipe": final_ry})
    assert out["encodes_assignment"] is True and "never be kept" in out["warning"]
    plain = _call("recipe_validate", {"recipe": QAOA})
    assert plain["encodes_assignment"] is False and "warning" not in plain
