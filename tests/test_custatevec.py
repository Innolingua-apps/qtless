"""CustatevecBackend agrees with ReshapeBackend on NumPy."""
import numpy as np
import pytest

import qtless
from qtless.backends import BACKENDS, ReshapeBackend
from qtless.device import get_device

pytestmark = pytest.mark.gpu


def _unitary(rng, k, dtype):
    d = 1 << k
    a = rng.normal(size=(d, d)) + 1j * rng.normal(size=(d, d))
    return np.linalg.qr(a)[0].astype(dtype)


@pytest.mark.parametrize("dtype,tol", [(np.complex64, 1e-5), (np.complex128, 1e-10)])
def test_matches_reshape(dtype, tol):
    dev = get_device("gpu")
    cp = dev.xp
    b = BACKENDS["custatevec"](cp)
    ref_b = ReshapeBackend(np)
    rng = np.random.default_rng(1)
    for n in range(2, 21):
        psi0 = rng.normal(size=1 << n) + 1j * rng.normal(size=1 << n)
        psi0 = (psi0 / np.linalg.norm(psi0)).astype(dtype)
        ref = psi0.copy()
        got = cp.asarray(psi0)
        for k in (1, 2, 4):
            if k > n:
                continue
            for _ in range(3):
                targets = tuple(int(t) for t in rng.permutation(n)[:k])
                M = _unitary(rng, k, dtype)
                ref = ref_b.apply(ref, M, targets, n)
                got = b.apply(got, M, targets, n)
        assert got.dtype == dtype
        assert abs(np.vdot(ref, dev.to_host(got))) > 1 - tol


def test_statevector_engine_and_batch():
    qtless.random_circuit(6, 4, seed=3)
    sv = qtless.StateVector(6, device="gpu", engine="custatevec")
    assert sv.backend.name == "custatevec"
    sv = qtless.StateVector(6, device="gpu", engine="custatevec", batch=2)
    assert sv.backend.name == "custatevec"


def test_probabilities_inherited():
    dev = get_device("gpu")
    b = BACKENDS["custatevec"](dev.xp)
    psi = dev.xp.zeros(8, dtype=np.complex64)
    psi[0] = 1
    X = np.array([[0, 1], [1, 0]], dtype=np.complex64)
    psi = b.apply(psi, X, (0,), 3)  # qubit 0 is most significant: index 4
    assert float(dev.to_host(b.probabilities(psi))[4]) == pytest.approx(1.0)


def _random_state(rng, n, dtype=np.complex128):
    psi = rng.normal(size=1 << n) + 1j * rng.normal(size=1 << n)
    return (psi / np.linalg.norm(psi)).astype(dtype)


def _pair(psi):
    """Same state on a custatevec StateVector and a NumPy reshape StateVector."""
    n = int(np.log2(psi.size))
    g = qtless.StateVector(n, device="gpu", engine="custatevec", dtype=psi.dtype)
    g.psi = g.xp.asarray(psi)
    r = qtless.StateVector(n, device="cpu", engine="reshape", dtype=psi.dtype)
    r.psi = psi.copy()
    return g, r


def test_expectation_matches_reshape():
    rng = np.random.default_rng(11)
    for n in range(2, 13):
        g, r = _pair(_random_state(rng, n))
        for _ in range(4):
            k = int(rng.integers(1, min(n, 5) + 1))
            qs = rng.permutation(n)[:k]
            s = " ".join(f"{rng.choice(list('XYZ'))}{q}" for q in qs)
            assert g.expectation(s) == pytest.approx(r.expectation(s), abs=1e-9)
        obs = {"X0": 0.5, f"Y0 Z{n-1}": -1.5, "Z1": 2.0, "X0 Y1": 0.25}
        assert g.expectation(obs) == pytest.approx(r.expectation(obs), abs=1e-9)


def test_marginal_matches_reshape():
    rng = np.random.default_rng(12)
    for n in range(2, 13):
        g, r = _pair(_random_state(rng, n))
        for k in range(1, min(n, 5) + 1):
            qs = [int(q) for q in rng.permutation(n)[:k]]  # unsorted on purpose
            np.testing.assert_allclose(g.marginal(qs), r.marginal(qs), atol=1e-10)
            qs = sorted(qs)
            np.testing.assert_allclose(g.marginal(qs), r.marginal(qs), atol=1e-10)


def test_sampling_distribution():
    rng = np.random.default_rng(13)
    shots = 20000
    for n in range(2, 13):
        g, r = _pair(_random_state(rng, n))
        idx = g.backend.sample_indices(g.psi, shots, 99)
        assert isinstance(idx, np.ndarray) and idx.shape == (shots,)
        assert idx.min() >= 0 and idx.max() < (1 << n)
        counts = np.bincount(idx, minlength=1 << n)
        p = r.probabilities()
        chi2 = np.sum((counts - shots * p) ** 2 / (shots * p))
        dof = (1 << n) - 1
        assert chi2 < dof + 6 * np.sqrt(2 * dof) + 10
        # deterministic for a fixed seed
        assert np.array_equal(idx, g.backend.sample_indices(g.psi, shots, 99))


@pytest.mark.slow
def test_readout_no_state_sized_temporaries():
    import cupy as cp

    n = 26
    sv = qtless.StateVector(n, device="gpu", engine="custatevec")
    sv.run(qtless.random_circuit(n, 1, seed=1))
    state_bytes = sv.psi.nbytes
    pool = cp.get_default_memory_pool()
    before = pool.total_bytes()
    sv.expectation("X0 Y3 Z25")
    sv.sample(1000, seed=1)
    sv.marginal([0, 5])
    assert pool.total_bytes() - before < state_bytes // 8


@pytest.mark.parametrize("n", [2, 3, 5, 8, 10])
@pytest.mark.parametrize("per_row", [False, True])
@pytest.mark.parametrize("k", [1, 2])
def test_batched_matches_numpy(n, per_row, k):
    dev = get_device("gpu")
    cp = dev.xp
    B = 3
    b = BACKENDS["custatevec"](cp)
    ref_b = BACKENDS["batched"](np)
    rng = np.random.default_rng(n * 10 + k)
    psi0 = rng.normal(size=(B, 1 << n)) + 1j * rng.normal(size=(B, 1 << n))
    ref = (psi0 / np.linalg.norm(psi0, axis=1, keepdims=True)).astype(np.complex128)
    got = cp.asarray(ref)
    for _ in range(4):
        targets = tuple(int(t) for t in rng.permutation(n)[:k])
        M = np.stack([_unitary(rng, k, np.complex128) for _ in range(B)]) if per_row else _unitary(rng, k, np.complex128)
        ref = ref_b.apply(ref, M, targets, n)
        got = b.apply(got, M, targets, n)
    assert got.shape == (B, 1 << n)
    assert np.allclose(dev.to_host(got), ref, atol=1e-10)


def test_statevector_batched_custatevec():
    import qtless as ql
    from qtless import Circuit, Param
    t = Param("t")
    c = Circuit(4)
    for q in range(4):
        c.h(q)
    c.rzz(t, 0, 1)
    c.rx(t * 0.5, 2)
    ts = np.linspace(0, 3, 5)
    sv = ql.StateVector(4, "gpu", engine="custatevec", dtype=np.complex128, batch=5).run(c, {"t": ts})
    loop = [ql.StateVector(4, "cpu", dtype=np.complex128).run(c, {"t": v}).expectation("Z0 Z1") for v in ts]
    assert np.allclose(sv.expectation("Z0 Z1"), loop)


def test_auto_engine_is_custatevec_on_nvidia():
    dev = get_device("gpu")
    assert qtless.StateVector(4, dev).engine == "custatevec"
    assert qtless.StateVector(4, dev, batch=2).engine == "custatevec"


def test_simulate_plan_names_custatevec():
    c = qtless.random_circuit(12, 4, seed=3)
    r = qtless.simulate(c, "Z0", device="gpu")
    assert r.plan.method == "statevector"
    assert "custatevec" in r.plan.explain()


def test_custatevec_fuses_five_qubits_by_default():
    assert qtless.StateVector(4, get_device("gpu")).max_fuse == 5
    assert qtless.StateVector(4, get_device("gpu"), engine="inplace").max_fuse == 4
