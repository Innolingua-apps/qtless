"""Suites: named, frozen lists of MaxCut instances."""
import itertools
from collections import Counter

import pytest

from qtless import store, suites
from qtless.suites import SuiteError


def _spec(**graphs):
    g = {"kind": "random_regular", "degree": 3, "n": [8, 10], "per_n": 4, "seed": 5}
    g.update(graphs)
    return {"suite": 1, "name": "t", "graphs": g}


def _connected(n, edges):
    adj = {v: set() for v in range(n)}
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    seen, todo = {0}, [0]
    while todo:
        for u in adj[todo.pop()] - seen:
            seen.add(u)
            todo.append(u)
    return len(seen) == n


def _brute(n, edges, weights):
    return max(sum(w for (a, b), w in zip(edges, weights) if x[a] != x[b])
               for x in itertools.product((0, 1), repeat=n))


def test_validate_fills_the_defaults():
    out = suites.validate({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 6}})
    assert out == {"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": [6], "per_n": 1, "seed": 0},
                   "weights": "unit", "held_out": 0.25}


def test_generation_is_determined_by_the_seed():
    a, b = suites.generate(_spec()), suites.generate(_spec())
    assert a == b and suites.suite_id(a) == suites.suite_id(b)
    c = suites.generate(_spec(seed=6))
    assert [x["edges"] for x in c] != [x["edges"] for x in a]
    assert suites.suite_id(c) != suites.suite_id(a) and len(suites.suite_id(a)) == 64


def test_random_regular_graphs_are_simple_connected_and_regular():
    xs = suites.generate(_spec())
    assert [x["n"] for x in xs] == [8] * 4 + [10] * 4 and [x["idx"] for x in xs] == list(range(8))
    for x in xs:
        assert all(a < b for a, b in x["edges"]) and len(set(map(tuple, x["edges"]))) == len(x["edges"])
        assert set(Counter(v for e in x["edges"] for v in e).values()) == {3}
        assert _connected(x["n"], x["edges"]) and x["weights"] == [1.0] * len(x["edges"])


@pytest.mark.parametrize("graphs, edges", [
    ({"kind": "ring", "n": [5]}, 5), ({"kind": "line", "n": [5]}, 4), ({"kind": "complete", "n": [5]}, 10),
])
def test_fixed_shapes(graphs, edges):
    (x,) = suites.generate({"suite": 1, "name": "t", "graphs": graphs})
    assert len(x["edges"]) == edges and _connected(5, x["edges"])


def test_erdos_renyi_graphs_are_connected():
    xs = suites.generate({"suite": 1, "name": "t", "graphs": {"kind": "erdos_renyi", "p_edge": 0.3, "n": [9],
                                                              "per_n": 6, "seed": 2}})
    assert len(xs) == 6 and all(_connected(9, x["edges"]) for x in xs)


def test_an_explicit_edge_list_is_one_instance():
    (x,) = suites.generate({"suite": 1, "name": "t", "graphs": {"kind": "edges", "edges": [[0, 1], [1, 2]]},
                            "held_out": 0})
    assert x["n"] == 3 and x["edges"] == [[0, 1], [1, 2]] and x["optimum"] == 2.0 and x["split"] == "dev"


@pytest.mark.parametrize("weights", ["unit", "uniform(0,1)"])
def test_the_optimum_matches_brute_force(weights):
    spec = _spec(n=[6, 7, 8], per_n=3, kind="erdos_renyi", p_edge=0.5)
    del spec["graphs"]["degree"]
    spec["weights"] = weights
    for x in suites.generate(spec):
        assert x["optimum"] == pytest.approx(_brute(x["n"], x["edges"], x["weights"]))
        if weights != "unit":
            assert all(0 <= w < 1 for w in x["weights"]) and len(set(x["weights"])) > 1


def test_every_size_appears_in_both_splits():
    xs = suites.generate(_spec(per_n=4))
    for n in (8, 10):
        assert Counter(x["split"] for x in xs if x["n"] == n) == {"dev": 3, "held_out": 1}
    tiny = suites.generate({**_spec(per_n=2), "held_out": 0.01})
    assert Counter(x["split"] for x in tiny) == {"dev": 2, "held_out": 2}
    none = suites.generate({**_spec(per_n=2), "held_out": 0})
    assert {x["split"] for x in none} == {"dev"}


def test_with_one_graph_per_size_the_split_is_over_all_instances():
    xs = suites.generate({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": [4, 5, 6, 7]}, "held_out": 0.25})
    assert Counter(x["split"] for x in xs) == {"dev": 3, "held_out": 1}


@pytest.mark.parametrize("spec, path, why", [
    ([], "", "JSON object"),
    ({"suite": 2, "name": "t", "graphs": {"kind": "ring", "n": 4}}, "suite", "version"),
    ({"suite": 1, "graphs": {"kind": "ring", "n": 4}}, "name", "name"),
    ({"suite": 1, "name": "a b", "graphs": {"kind": "ring", "n": 4}}, "name", "name"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 4}, "seed": 1}, "seed", "unknown field"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "star", "n": 4}}, "graphs.kind", "ring"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 4, "degree": 3}}, "graphs.degree", "unknown field"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 27}}, "graphs.n", "26"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 2}}, "graphs.n", "3"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": [4, 5], "per_n": 33}}, "graphs.per_n", "64"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "random_regular", "n": 4}}, "graphs.degree", "degree"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "random_regular", "degree": 3, "n": 7}}, "graphs.n", "even"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "erdos_renyi", "p_edge": 0, "n": 7}}, "graphs.p_edge", "p_edge"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "edges", "edges": [[0, 1], [2, 3]]}}, "graphs.edges", "connected"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "edges", "edges": [[0, 0]]}}, "graphs.edges[0]", "edge"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 4}, "weights": "gauss"}, "weights", "unit"),
    ({"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": 4}, "held_out": 1}, "held_out", "0"),
])
def test_spec_errors_name_the_path(spec, path, why):
    with pytest.raises(SuiteError, match=why) as ei:
        suites.validate(spec)
    assert ei.value.path == path and ei.value.hint


def test_a_created_suite_is_frozen_against_generator_changes(tmp_path, monkeypatch):
    s = store.Store(tmp_path)
    made = suites.create(s, _spec())
    monkeypatch.setattr(suites, "_random_regular", lambda rng, n, degree: [(v, (v + 1) % n) for v in range(n)])
    assert suites.generate(_spec())[0]["edges"] != made["instances"][0]["edges"]
    assert suites.get(s, "t") == made and made["id"] == suites.suite_id(made["instances"])


def test_create_is_idempotent_and_names_are_taken(tmp_path):
    s = store.Store(tmp_path)
    a = suites.create(s, _spec())
    assert suites.create(s, _spec()) == a
    with pytest.raises(SuiteError, match="already") as ei:
        suites.create(s, _spec(seed=9))
    assert ei.value.path == "name"


def test_builtin_suites_are_created_on_first_use(tmp_path, monkeypatch):
    s = store.Store(tmp_path)
    small = suites.get(s, "3reg-small")
    assert [x["n"] for x in small["instances"]] == [10] * 4 + [12] * 4 + [14] * 4 + [16] * 4
    assert Counter(x["split"] for x in small["instances"]) == {"dev": 12, "held_out": 4}
    monkeypatch.setattr(suites, "generate", lambda spec: pytest.fail("generated again"))
    assert suites.get(s, "3reg-small") == small
    assert suites.BUILTIN["3reg-medium"]["graphs"] == {"kind": "random_regular", "degree": 3,
                                                       "n": [18, 20, 22, 24], "per_n": 4, "seed": 2}
    with pytest.raises(SuiteError, match="3reg-small") as ei:
        suites.get(s, "nope")
    assert ei.value.path == "suite"


def test_an_instance_is_a_recipe_graph(tmp_path):
    s = store.Store(tmp_path)
    suites.create(s, _spec())
    g = suites.instance_graph(s, "t", 5)
    x = s.suite("t")["instances"][5]
    assert g == {"n": x["n"], "edges": x["edges"], "weights": x["weights"]}
    with pytest.raises(SuiteError, match="0..7") as ei:
        suites.instance_graph(s, "t", 8)
    assert ei.value.path == "instance"


def test_a_recipe_runs_on_a_suite_instance(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless import mcp_server, tools
    from qtless.recipe import QAOA, build

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    s = store.Store(tmp_path)
    suites.create(s, _spec())
    c = tools.load_circuit({"recipe": QAOA, "graph": {"suite": "t", "instance": 2}, "p": 1})
    assert c.ops == build(QAOA, suites.instance_graph(s, "t", 2), 1).ops
    with pytest.raises(SuiteError) as ei:
        tools.load_circuit({"recipe": QAOA, "graph": {"suite": "t", "instance": 2, "n": 3}, "p": 1})
    assert ei.value.path == "graph.n"
    err = tools.core._tool_error(SuiteError("instance", "instance must be one of 0..7, got 9", "suite_get"))
    assert str(err).startswith("[suite_invalid] instance: ")
    with pytest.raises(ToolError, match=r"\[suite_invalid\] suite: no suite named 'nope'"):
        import anyio
        anyio.run(mcp_server.server.call_tool, "plan",
                  {"circuit": {"recipe": QAOA, "graph": {"suite": "nope", "instance": 0}, "p": 1}, "observable": "Z0"})
