"""Expectations estimated from shots in rotated bases, with a standard error."""
import json
import math

import anyio
import numpy as np
import pytest

import qtless as ql
from qtless import qasm
from qtless.sampling import measurement_bases

# Bell pair with Bob rotated by -pi/4: the four CHSH correlators are all +-1/sqrt(2)
CHSH_CIRCUIT = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1]; ry(-0.7853981633974483) q[1];'
CHSH = "Z0 Z1 - Z0 X1 + X0 Z1 + X0 X1"


def test_bases_group_qubitwise_commuting_terms():
    groups = measurement_bases("Z0 Z1 + 0.5 Z0 + X2 + Z0 X1 + 2")
    bases = [b for b, _ in groups]
    # X2 shares Z0 Z1's basis (different qubits); Z0 X1 clashes on qubit 1; the constant needs no shots
    assert bases == [{0: "Z", 1: "Z", 2: "X"}, {0: "Z", 1: "X"}]
    assert sum(len(t) for _, t in groups) == 4


def test_sampled_chsh_reaches_2_sqrt2_with_the_analytic_error():
    c = qasm.parse(CHSH_CIRCUIT)
    exact = ql.simulate(c, CHSH, device="cpu").expectation
    assert exact == pytest.approx(2 * math.sqrt(2), abs=1e-5)
    shots = 4000
    r = ql.simulate(c, CHSH, shots=shots, sampled_expectation=True, seed=11, device="cpu")
    assert r.exactness.kind == "sampled" and r.info["total_shots"] == 4 * shots
    # four bases, each term with <P>^2 = 1/2: variance (1 - 1/2)/shots per term
    analytic = math.sqrt(4 * 0.5 / shots)
    assert r.exactness.estimate == pytest.approx(analytic, rel=0.1)
    assert abs(r.expectation - exact) < 3 * analytic


def test_spread_over_seeds_matches_the_reported_error():
    c = qasm.parse(CHSH_CIRCUIT)
    vals = [ql.simulate(c, CHSH, shots=500, sampled_expectation=True, seed=s, device="cpu").expectation
            for s in range(60)]
    assert np.std(vals) == pytest.approx(math.sqrt(4 * 0.5 / 500), rel=0.3)


def test_sampled_expectation_needs_observable_and_shots():
    with pytest.raises(ValueError, match="both an observable and shots"):
        ql.simulate(qasm.parse(CHSH_CIRCUIT), CHSH, sampled_expectation=True)


def test_mcp_run_records_a_sampled_estimate(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from qtless.mcp_server import server

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    out = anyio.run(server.call_tool, "run", {"circuit": CHSH_CIRCUIT, "observable": CHSH, "shots": 4000,
                                              "sampled_expectation": True, "seed": 5, "record": True})
    d = out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)
    assert d["exactness"]["kind"] == "sampled" and d["exactness"]["estimate"] > 0
    assert abs(d["expectation"] - 2 * math.sqrt(2)) < 4 * d["exactness"]["estimate"]
    from qtless.store import Store

    assert Store(tmp_path).runs()[0]["kind"] == "sampled"
