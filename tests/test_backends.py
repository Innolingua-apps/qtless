"""Every state-vector backend agrees with ReshapeBackend on NumPy (complex128)."""
import numpy as np
import pytest

import qtless
from qtless.backends import BACKENDS, Backend, ReshapeBackend, make_backend
from qtless.device import get_device

PAULIS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (5, 3, 1)]  # (xmask, zmask, ny) before clipping


def _run(backend, circuit, n):
    xp = backend.xp
    psi = xp.zeros(1 << n, dtype=np.complex128)
    psi[0] = 1
    for op in circuit.ops:
        psi = backend.apply(psi, np.asarray(op.matrix(None), dtype=np.complex128), op.qubits, n)
    return psi


def _check(name, dev):
    ref_b = ReshapeBackend(np)
    b = make_backend(name, dev.xp)
    assert isinstance(b, Backend)
    for n in range(2, 11):
        c = qtless.random_circuit(n, 4, seed=n)
        ref = _run(ref_b, c, n)
        psi = _run(b, c, n)
        got = dev.to_host(psi)
        assert abs(np.vdot(ref, got)) > 1 - 1e-5
        mask = (1 << n) - 1
        for xm, zm, ny in PAULIS:
            xm &= mask
            zm &= mask
            # ny must equal popcount(xm & zm) for a Hermitian Pauli string
            ny = bin(xm & zm).count("1")
            e_ref = ref_b.expect_pauli(ref, xm, zm, ny, n)
            e = dev.to_host(b.expect_pauli(psi, xm, zm, ny, n))
            assert abs(complex(e) - complex(e_ref)) < 1e-6
        np.testing.assert_allclose(dev.to_host(b.probabilities(psi)), ref_b.probabilities(ref), atol=1e-6)
        s_ref = ref_b.sample_indices(ref, 200, 7)
        s = b.sample_indices(psi, 200, 7)
        assert isinstance(s, np.ndarray)
        assert s.shape == (200,)
        assert s.min() >= 0 and s.max() <= mask
        # same seed, same state (up to rounding): nearly identical draws
        assert np.mean(s == s_ref) > 0.95


@pytest.mark.parametrize("name", ["inplace", "reshape"])
def test_backend_cpu(name):
    _check(name, get_device("cpu"))


@pytest.mark.gpu
@pytest.mark.parametrize("name", ["inplace", "reshape"])
def test_backend_gpu(name):
    _check(name, get_device("gpu"))


def test_batched_cpu_matches_reshape():
    dev = get_device("cpu")
    n = 5
    c = qtless.random_circuit(n, 3, seed=1)
    ref = _run(ReshapeBackend(np), c, n)
    b = make_backend("batched", np)
    psi = np.zeros((2, 1 << n), dtype=np.complex128)
    psi[:, 0] = 1
    for op in c.ops:
        psi = b.apply(psi, np.asarray(op.matrix(None), dtype=np.complex128), op.qubits, n)
    for row in psi:
        assert abs(np.vdot(ref, row)) > 1 - 1e-5
    assert b.probabilities(psi).shape == (2, 1 << n)
    assert dev.name


@pytest.mark.gpu
def test_batched_gpu_matches_reshape():
    dev = get_device("gpu")
    n = 5
    c = qtless.random_circuit(n, 3, seed=1)
    ref = _run(ReshapeBackend(np), c, n)
    b = make_backend("batched", dev.xp)
    psi = dev.xp.zeros((2, 1 << n), dtype=np.complex128)
    psi[:, 0] = 1
    for op in c.ops:
        psi = b.apply(psi, np.asarray(op.matrix(None), dtype=np.complex128), op.qubits, n)
    for row in dev.to_host(psi):
        assert abs(np.vdot(ref, row)) > 1 - 1e-5


def test_registry():
    assert set(BACKENDS) == {"inplace", "reshape", "batched", "custatevec"}
    for k, cls in BACKENDS.items():
        assert cls.name == k
    with pytest.raises(ValueError, match="reshape"):
        make_backend("nope", np)


def _marginal_ref(psi, qubits, n):
    p = (np.abs(psi) ** 2).reshape((2,) * n)
    rest = tuple(a for a in range(n) if a not in qubits)
    m = p.sum(axis=rest)  # remaining axes in ascending qubit order
    order = np.argsort(np.argsort(qubits))
    return np.transpose(m, order).reshape(-1)


def _check_marginal(name, dev):
    b = make_backend(name, dev.xp)
    rng = np.random.default_rng(5)
    for n in range(2, 11):
        psi = rng.normal(size=1 << n) + 1j * rng.normal(size=1 << n)
        psi = (psi / np.linalg.norm(psi)).astype(np.complex128)
        for k in range(1, min(n, 4) + 1):
            qs = [int(q) for q in rng.permutation(n)[:k]]
            got = b.marginal_probabilities(dev.xp.asarray(psi), qs, n)
            assert isinstance(got, np.ndarray) and got.shape == (1 << k,)
            np.testing.assert_allclose(got, _marginal_ref(psi, qs, n), atol=1e-10)


@pytest.mark.parametrize("name", ["inplace", "reshape"])
def test_marginal_cpu(name):
    _check_marginal(name, get_device("cpu"))


@pytest.mark.gpu
@pytest.mark.parametrize("name", ["inplace", "reshape"])
def test_marginal_gpu(name):
    _check_marginal(name, get_device("gpu"))


def test_statevector_marginal():
    sv = qtless.StateVector(4, device="cpu")
    sv.run(qtless.random_circuit(4, 3, seed=2))
    np.testing.assert_allclose(sv.marginal([3, 1]), _marginal_ref(sv.statevector(), [3, 1], 4), atol=1e-6)
    with pytest.raises(ValueError):
        qtless.StateVector(4, device="cpu", batch=2).marginal([0])


def test_parity_takes_only_the_values():
    import inspect

    from qtless.backends import _parity

    assert list(inspect.signature(_parity).parameters) == ["v"]
    v = np.arange(16, dtype=np.int64)
    assert _parity(v).tolist() == [bin(int(i)).count("1") & 1 for i in v]


@pytest.mark.gpu
def test_custatevec_prepare_helper():
    from qtless.backends import CustatevecBackend

    xp = get_device("gpu").xp
    be = CustatevecBackend(xp)
    psi = xp.zeros(8, dtype=xp.complex64)
    dt, compute, M_np, tcs = be._prepare(psi, np.eye(2), (0, 2), 3)
    assert M_np.dtype == np.complex64 and M_np.flags["C_CONTIGUOUS"]
    assert tcs == [0, 2]
    assert be._handle is not None
    with pytest.raises(ValueError):
        be._prepare(xp.zeros(8, dtype=xp.float32), np.eye(2), (0,), 3)
