"""Pauli propagation on CuPy arrays gives the CPU result."""
import numpy as np
import pytest

import qtless as ql
from qtless import PauliPropagator


def _kicked_ising(n, steps, theta=0.6, jz=-np.pi / 4):
    c = ql.Circuit(n)
    for _ in range(steps):
        for q in range(n):
            c.rx(theta, q)
        for q in range(0, n - 1, 2):
            c.rzz(jz, q, q + 1)
        for q in range(1, n - 1, 2):
            c.rzz(jz, q, q + 1)
    return c


CASES = [  # (circuit, observable, min_coeff, depolarizing, max_weight)
    (_kicked_ising(70, 5), "Z35", 1e-4, 0.0, None),          # two words per string
    (_kicked_ising(12, 6), "Z0 Z11 + 0.5 X6", 1e-3, 0.01, None),
    (ql.random_circuit(10, 6, seed=4), "Z3 X4", 1e-3, 0.0, 6),
]


def _run(device, circ, obs, mc, dep, mw):
    return PauliPropagator(circ.num_qubits, min_coeff=mc, depolarizing=dep, max_weight=mw,
                           device=device).expectation(circ, obs)


@pytest.mark.parametrize("case", range(len(CASES)))
def test_sort_merge_matches_dense_reference_on_cpu(case):
    circ, obs, mc, dep, mw = CASES[case]
    if circ.num_qubits > 12:
        pytest.skip("dense reference only up to 12 qubits")
    r = _run("cpu", circ, obs, 0.0, dep, None)
    assert r.error_bound == 0
    ref = ql.simulate(circ, obs, method="statevector", device="cpu", dtype=np.complex128,
                      depolarizing=dep, trajectories=1) if not dep else None
    if ref is not None:
        assert r.value == pytest.approx(ref.expectation, abs=1e-10)


@pytest.mark.gpu
@pytest.mark.parametrize("case", range(len(CASES)))
def test_gpu_equals_cpu(case):
    circ, obs, mc, dep, mw = CASES[case]
    a, b = _run("cpu", circ, obs, mc, dep, mw), _run("gpu", circ, obs, mc, dep, mw)
    assert (b.max_terms, b.final_terms) == (a.max_terms, a.final_terms)
    assert b.value == pytest.approx(a.value, abs=1e-12)
    assert b.error_bound == pytest.approx(a.error_bound, rel=1e-12, abs=1e-15)
    assert b.error_estimate == pytest.approx(a.error_estimate, rel=1e-12, abs=1e-15)


@pytest.mark.gpu
def test_on_drop_gets_host_arrays_on_gpu():
    seen = []
    pp = PauliPropagator(8, min_coeff=1e-2, device="gpu", on_drop=lambda s, X, Z, c: seen.append(type(c)))
    pp.expectation(_kicked_ising(8, 4), "Z4")
    assert seen and all(t is np.ndarray for t in seen)


@pytest.mark.gpu
def test_gpu_from_starts_on_cpu_and_moves_when_strings_grow():
    circ = _kicked_ising(40, 5)
    a = PauliPropagator(40, min_coeff=1e-4).expectation(circ, "Z20")
    small = PauliPropagator(40, min_coeff=1e-4, device="gpu", gpu_from=10**9)
    big = PauliPropagator(40, min_coeff=1e-4, device="gpu", gpu_from=50)
    for pp in (small, big):
        r = pp.expectation(circ, "Z20")
        assert (r.max_terms, r.final_terms) == (a.max_terms, a.final_terms)
        assert r.value == pytest.approx(a.value, abs=1e-12)
    assert (small.ran_on, big.ran_on) == ("cpu", "gpu")
    assert a.max_terms > 50


@pytest.mark.gpu
def test_simulate_reports_where_pauliprop_ran():
    r = ql.simulate(_kicked_ising(40, 3), "Z20", method="pauliprop", device="gpu")
    assert r.info["pauliprop_device"] in ("cpu", "gpu")
    assert ql.simulate(_kicked_ising(40, 3), "Z20", method="pauliprop", device="cpu").info["pauliprop_device"] == "cpu"
