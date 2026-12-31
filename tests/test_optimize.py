"""Minimise an expectation with adjoint gradients, directly and through MCP."""
import json

import anyio
import numpy as np
import pytest

from qtless import families, qasm
from qtless.optimize import minimize

# the 12-node 3-regular graph of the QAOA MaxCut scenario (docs/scenarios/qaoa_maxcut.md)
EDGES = [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11],
         [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]]
COST = " + ".join(f"Z{a} Z{b}" for a, b in EDGES)


def test_one_parameter_reaches_the_analytic_minimum():
    c = qasm.parse('OPENQASM 3.0; input float t; qubit[1] q; ry(t) q[0];')
    r = minimize(c, "Z0", start={"t": 0.3}, device="cpu")
    assert r.converged and r.value == pytest.approx(-1.0, abs=1e-9)
    assert r.params["t"] % (2 * np.pi) == pytest.approx(np.pi, abs=1e-4)


def test_fixed_parameters_stay_put_and_bad_starts_are_named():
    c = families.build({"family": "qaoa_maxcut", "n": 4, "layers": 1})
    r = minimize(c, "Z0 Z1 + Z1 Z2 + Z2 Z3 + Z3 Z0", fixed={"beta": 0.4}, device="cpu")
    assert r.params["beta"] == 0.4 and set(r.params) == {"gamma", "beta"}
    with pytest.raises(ValueError, match="not free"):
        minimize(c, "Z0", start={"beta": 1.0}, fixed={"beta": 0.4}, device="cpu")


def test_restarts_are_seeded_and_keep_the_best():
    c = families.build({"family": "qaoa_maxcut", "n": 6, "layers": 2})
    obs = " + ".join(f"Z{q} Z{(q + 1) % 6}" for q in range(6))
    a = minimize(c, obs, restarts=3, seed=7, device="cpu")
    b = minimize(c, obs, restarts=3, seed=7, device="cpu")
    assert len(a.starts) == 4 and a.value == b.value
    assert a.value == pytest.approx(min(s["value"] for s in a.starts))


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


def test_mcp_optimize_p3_qaoa_in_one_call():
    # the scenario's hand-driven sweeps reached -10.0226; the optimiser must do at least as well
    start = {"gamma1": 0.2, "gamma2": 0.4, "gamma3": 0.5, "beta1": 1.0, "beta2": 1.2, "beta3": 1.38}
    out = _call("optimize", {"circuit": {"family": "qaoa_maxcut", "edges": EDGES, "layers": 3},
                             "observable": COST, "start": start, "device": "cpu"})
    assert out["converged"] and out["value"] <= -10.02
    assert out["expectation"] == pytest.approx(out["value"], abs=1e-4)
    assert out["exactness"]["kind"] == "exact" and out["method"] == "statevector"
    assert out["history"][-1] == pytest.approx(out["value"], abs=1e-5) and len(out["history"]) <= 51


def test_mcp_optimize_refuses_what_it_cannot_do():
    out = _call("optimize", {"circuit": {"family": "ghz", "n": 3}, "observable": "Z0"})
    assert "[invalid_request]" in out["error"] and "no symbolic parameters" in out["error"]
    wide = {"family": "kicked_ising", "n": 60, "steps": 1, "theta_h": "theta"}
    out = _call("optimize", {"circuit": wide, "observable": "Z0", "device": "cpu"})
    assert "[method_unsuitable]" in out["error"] and "sweep" in out["error"]


def test_mcp_optimize_records_the_optimum(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = 'OPENQASM 3.0; input float t; qubit[1] q; ry(t) q[0];'
    out = _call("optimize", {"circuit": c, "observable": "Z0", "start": {"t": 0.5}, "record": True,
                             "device": "cpu"})
    from qtless.store import Store

    runs = Store(tmp_path).runs()
    assert [r["id"] for r in runs] == [out["run_id"]]
    assert runs[0]["expectation"] == pytest.approx(-1.0, abs=1e-6)
