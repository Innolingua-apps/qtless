"""Exact classical references (MaxCut, ground energy) and the baseline tool."""
import json
from functools import reduce

import anyio
import numpy as np
import pytest

from qtless.baselines import ground_energy, maxcut
from qtless.pauli import PauliSum

# the 12-node 3-regular graph of the QAOA MaxCut scenario: MaxCut 16
EDGES = [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11],
         [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]]


def _random_graph(n, p, seed):
    rng = np.random.default_rng(seed)
    return [[a, b, float(rng.integers(1, 5))] for a in range(n) for b in range(a + 1, n) if rng.random() < p]


def test_maxcut_of_the_scenario_graph():
    r = maxcut(EDGES)
    assert r.value == 16 and r.optimal and r.method == "exhaustive"
    x = [int(ch) for ch in r.assignment]
    assert sum(x[a] != x[b] for a, b in EDGES) == 16


def test_branch_and_bound_matches_exhaustive():
    for seed in range(3):
        g = _random_graph(18, 0.35, seed)
        a, b = maxcut(g), maxcut(g, exhaustive_max=4)
        assert b.method == "branch and bound" and b.optimal and b.value == a.value


def test_36_nodes_against_a_known_optimum():
    # three disjoint copies of the scenario graph: the optimum is 3 * 16, too many nodes to enumerate
    g = [[a + 12 * k, b + 12 * k] for k in range(3) for a, b in EDGES]
    r = maxcut(g)
    assert r.method == "branch and bound" and r.optimal and r.value == 48


def test_a_search_that_runs_out_of_time_reports_bounds():
    r = maxcut(_random_graph(34, 0.5, 1), time_limit=0.5)
    assert not r.optimal and r.upper_bound > r.value and "stopped" in r.notes[-1]


def test_maxcut_refuses_what_it_cannot_do():
    with pytest.raises(ValueError, match="past the exact MaxCut limit"):
        maxcut([[0, 41]])
    with pytest.raises(ValueError, match="self-loop"):
        maxcut([[1, 1]])


_P = {"X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]), "Z": np.diag([1, -1])}


def _exact(obs, n):
    H = sum(c * reduce(np.kron, [_P.get(ps.get(q), np.eye(2)) for q in range(n)]) for c, ps in obs.terms)
    return np.linalg.eigvalsh(H)[0]


def _tfim(n, h, periodic=False):
    """-sum Z_i Z_i+1 - h sum X_i"""
    zz = [f"Z{i} Z{(i + 1) % n}" for i in range(n if periodic else n - 1)]
    return "-1 " + " - ".join(zz + [f"{h} X{i}" for i in range(n)])


def test_ground_energy_matches_exact_diagonalisation():
    for spec, n in ((_tfim(10, 0.7), 10), ("0.5 X0 Y1 + 0.3 Y0 Z2 + Z1 Z2 - 0.8 X2 + 0.4 Y1 Y2", 3)):
        obs = PauliSum.parse(spec)
        r = ground_energy(spec)
        assert r.converged and r.num_qubits == n
        assert r.energy == pytest.approx(_exact(obs, n), abs=1e-8)


def test_ground_energy_of_the_periodic_tfim_at_criticality():
    n = 16  # E0 = -sum_k sqrt(2 + 2 cos k), k = (2m + 1) pi / n
    k = (2 * np.arange(n) + 1) * np.pi / n
    r = ground_energy(_tfim(n, 1.0, periodic=True))
    assert r.residual < 1e-6 and r.energy == pytest.approx(-np.sum(np.sqrt(2 + 2 * np.cos(k))), abs=1e-8)


def _call(name, args):
    pytest.importorskip("mcp")
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    async def go():
        try:
            out = await server.call_tool(name, args)
        except ToolError as e:
            return {"error": str(e)}
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    return anyio.run(go)


def test_mcp_baseline_rates_a_stored_qaoa_run(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    cost = " + ".join(f"Z{a} Z{b}" for a, b in EDGES)
    run = _call("run", {"circuit": {"family": "qaoa_maxcut", "edges": EDGES, "layers": 1}, "observable": cost,
                        "params": {"gamma": 0.4, "beta": 1.2}, "record": True, "device": "cpu"})
    out = _call("baseline", {"problem": "maxcut", "edges": EDGES, "run_id": run["run_id"]})
    assert out["max_cut"] == 16 and out["optimal"]
    assert out["expected_cut"] == pytest.approx((18 - run["expectation"]) / 2, rel=1e-6)
    assert out["approximation_ratio"] == pytest.approx(out["expected_cut"] / 16, rel=1e-6)
    wrong = _call("baseline", {"problem": "maxcut", "edges": EDGES[:-1], "run_id": run["run_id"]})
    assert "[invalid_request]" in wrong["error"] and "other than the cost" in wrong["error"]


def test_mcp_baseline_ground_energy_and_errors():
    out = _call("baseline", {"problem": "ground_energy", "observable": _tfim(8, 0.5), "device": "cpu"})
    assert out["converged"] and out["energy"] == pytest.approx(_exact(PauliSum.parse(_tfim(8, 0.5)), 8), abs=1e-8)
    assert "[invalid_request]" in _call("baseline", {"problem": "tsp"})["error"]
    assert "[too_large]" in _call("baseline", {"problem": "maxcut", "edges": [[0, 50]]})["error"]
