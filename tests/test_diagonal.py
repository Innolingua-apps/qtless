"""Runs of diagonal gates as one phase multiply, a diagonal observable as one sum, in the
engine and in the adjoint gradient. Each case is checked against the gate-by-gate path."""
import numpy as np
import pytest

from qtless.circuit import Circuit, Param
from qtless.recipe import QAOA, build
from qtless.statevector import StateVector

RING8 = {"n": 8, "edges": [[i, (i + 1) % 8] for i in range(8)] + [[0, 4], [2, 6]],
         "weights": [1, 2, 1, 1.5, 1, 1, 0.5, 1, 1, 2]}
MA = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e} + 0.3"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}


def _cost(graph):
    return " + ".join(f"{w} Z{a} Z{b}" for (a, b), w in zip(graph["edges"], graph["weights"]))


def _mixed():
    """Every diagonal gate kind, parameters with scale and offset, numbers, and a non-diagonal gate
    inside, so runs start and stop."""
    t, u = Param("t"), Param("u")
    c = Circuit(4)
    for q in range(4):
        c.h(q)
    c.rz(2 * t + 0.1, 0).p(u, 1).rzz(-t, 1, 2).crz(0.7 * u, 2, 3).cp(t + 1.0, 3, 0).z(1).s(2).sdg(3).t(0)
    c.tdg(1).cz(0, 2).i(3).rz(0.4, 1)
    c.rx(u, 2)
    c.rzz(u, 0, 3).p(-0.5 * t, 2)
    c.ry(t, 1)
    return c


def _rng_binding(names, seed=0):
    r = np.random.default_rng(seed)
    return {k: float(r.uniform(0, np.pi)) for k in names}


def _xruns():
    """Runs of rx (an X layer is H, a diagonal, H): shared and own parameters, numbers, a qubit twice."""
    t, u = Param("t"), Param("u")
    c = Circuit(5)
    for q in range(5):
        c.h(q)
    c.rzz(t, 0, 1).rzz(u, 2, 3).rzz(0.4, 3, 4)
    c.rx(2 * t, 0).rx(2 * t, 1).rx(u + 0.2, 2).rx(0.3, 3).rx(-t, 0).rx(u, 4)
    c.cx(0, 2)
    c.rx(u, 1).rx(t, 3)
    return c


CASES = [
    ("qaoa p=2", lambda: build(QAOA, RING8, 2), _cost(RING8)),
    ("ma-qaoa p=2", lambda: build(MA, RING8, 2), _cost(RING8)),
    ("mixed gates", _mixed, "Z0 Z1 + 0.5 Z2 - Z1 Z3 + 0.25 Z0"),
    ("non-diagonal observable", _mixed, "X0 X1 + Z2 + 0.3 Y3 Z0"),
    ("x runs", _xruns, "Z0 Z1 + Z2 Z3 - 0.5 Z4"),
]


@pytest.mark.parametrize("name, make, obs", CASES, ids=[c[0] for c in CASES])
def test_gradients_match_gate_by_gate(name, make, obs):
    c = make()
    b = _rng_binding(c.parameters)
    fast = StateVector(c.num_qubits, "cpu", dtype=np.complex128)
    slow = StateVector(c.num_qubits, "cpu", dtype=np.complex128, diagonal=False)
    v1, g1 = fast.gradient(c, obs, b)
    v2, g2 = slow.gradient(c, obs, b)
    assert sum(kind == "diag" for kind, _ in fast._segments(c)) >= (2 if "p=2" in name else 1)
    assert v1 == pytest.approx(v2, abs=1e-12)
    for k in c.parameters:
        assert g1[k] == pytest.approx(g2[k], abs=1e-12), k
    # and against a finite difference, so the reference path is not the only witness
    k = c.parameters[0]
    h = 1e-6
    up = slow.reset().run(c, {**b, k: b[k] + h}).expectation(obs)
    dn = slow.reset().run(c, {**b, k: b[k] - h}).expectation(obs)
    assert g1[k] == pytest.approx((up - dn) / (2 * h), abs=1e-6)


@pytest.mark.parametrize("name, make, obs", CASES[:3], ids=[c[0] for c in CASES[:3]])
def test_states_and_values_match(name, make, obs):
    c = make()
    b = _rng_binding(c.parameters, seed=1)
    fast = StateVector(c.num_qubits, "cpu", dtype=np.complex128).run(c, b)
    slow = StateVector(c.num_qubits, "cpu", dtype=np.complex128, diagonal=False).run(c, b)
    np.testing.assert_allclose(fast.statevector(), slow.statevector(), atol=1e-12)
    assert fast.expectation(obs) == pytest.approx(slow.expectation(obs), abs=1e-12)


def test_batched_parameters():
    c = build(QAOA, RING8, 2)
    B = 3
    b = {k: np.linspace(0.1, 1.2, B) + i for i, k in enumerate(c.parameters)}
    obs = _cost(RING8)
    fast = StateVector(8, "cpu", dtype=np.complex128, batch=B)
    slow = StateVector(8, "cpu", dtype=np.complex128, batch=B, diagonal=False)
    np.testing.assert_allclose(fast.reset().run(c, b).statevector(), slow.reset().run(c, b).statevector(), atol=1e-12)
    v1, g1 = fast.gradient(c, obs, b)
    v2, g2 = slow.gradient(c, obs, b)
    np.testing.assert_allclose(v1, v2, atol=1e-12)
    for k in c.parameters:
        np.testing.assert_allclose(g1[k], g2[k], atol=1e-12)


def test_complex64_state():
    c = build(QAOA, RING8, 1)
    b = _rng_binding(c.parameters, seed=2)
    fast = StateVector(8, "cpu").run(c, b)
    slow = StateVector(8, "cpu", diagonal=False).run(c, b)
    assert fast.psi.dtype == np.complex64
    np.testing.assert_allclose(fast.statevector(), slow.statevector(), atol=1e-5)


@pytest.mark.parametrize("batch", [None, 3])
def test_a_complex64_gradient_stays_in_single_precision(batch):
    # The kept arrays follow the state's precision, so no pass upcasts to FP64
    from qtless.diagonal import Run

    c = build(MA, RING8, 2)
    b = _rng_binding(c.parameters, seed=4)
    if batch:
        b = {k: v + np.linspace(0, 0.3, batch) for k, v in b.items()}
    obs = _cost(RING8)
    single = StateVector(8, "cpu", dtype=np.complex64, batch=batch)
    v1, g1 = single.gradient(c, obs, b)
    v2, g2 = StateVector(8, "cpu", dtype=np.complex128, batch=batch).gradient(c, obs, b)
    np.testing.assert_allclose(v1, v2, atol=1e-4)
    for k in c.parameters:
        np.testing.assert_allclose(g1[k], g2[k], atol=1e-4)
    runs = [v for v in single._cache.values() if isinstance(v, Run)]
    diag = [v for v in single._cache.values() if isinstance(v, np.ndarray)]
    assert runs and diag
    for r in runs:
        assert r.C.dtype == np.float32 and all(S.dtype == np.float32 for S in r.S.values())
        assert r.phase(b, np.complex64).dtype == np.complex64
        lam = single.psi.copy()
        assert all(np.asarray(g).dtype == np.float32 for g in r.gradients(lam, single.psi).values())
    assert all(d.dtype == np.float32 for d in diag)


def test_a_run_too_large_for_the_budget_falls_back():
    c = build(MA, RING8, 1)
    b = _rng_binding(c.parameters, seed=3)
    sv = StateVector(8, "cpu", dtype=np.complex128)
    sv.diagonal_budget = 3 * (1 << 8) * 8  # fewer arrays than the run's parameters need
    v1, g1 = sv.gradient(c, _cost(RING8), b)
    assert all(kind == "ops" for kind, _ in sv._segments(c))
    v2, g2 = StateVector(8, "cpu", dtype=np.complex128, diagonal=False).gradient(c, _cost(RING8), b)
    assert v1 == pytest.approx(v2, abs=1e-12)
    assert all(g1[k] == pytest.approx(g2[k], abs=1e-12) for k in c.parameters)


def test_x_layers_are_diagonal_runs_in_the_gradient():
    c = build(QAOA, RING8, 2)
    sv = StateVector(8, "cpu", dtype=np.complex128)
    kinds = [kind for kind, _ in sv._segments(c, x_runs=True)]
    assert kinds.count("xdiag") == 2 and kinds.count("diag") == 2
    assert "xdiag" not in [kind for kind, _ in sv._segments(c)]  # the forward run keeps rx fused
