"""Noisy Monte Carlo trajectories on the state vector, checked against an exact
density-matrix reference on a few qubits. Noise follows every gate on each qubit it touched."""
import numpy as np
import pytest

import qtless as ql
from qtless.pauli import PauliSum

PAULI = {"I": np.eye(2), "X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]),
         "Z": np.diag([1.0, -1.0])}


def _embed(M, qubits, n):
    """Full 2^n operator for M on `qubits` (qubit 0 most significant)."""
    k, rest = len(qubits), [q for q in range(n) if q not in qubits]
    M = np.asarray(M, dtype=complex).reshape((2,) * (2 * k))
    full = np.multiply.outer(M, np.eye(2 ** len(rest)).reshape((2,) * (2 * len(rest))))
    # axes now: out(qubits), in(qubits), out(rest), in(rest); reorder to out(0..n-1), in(0..n-1)
    pos = {q: i for i, q in enumerate(qubits)}
    out = [pos[q] if q in pos else 2 * k + rest.index(q) for q in range(n)]
    inn = [k + pos[q] if q in pos else 2 * k + len(rest) + rest.index(q) for q in range(n)]
    return full.transpose(out + inn).reshape(2 ** n, 2 ** n)


def density_reference(circ, obs, depol=0.0, damp=0.0, readout=0.0):
    n = circ.num_qubits
    rho = np.zeros((2 ** n, 2 ** n), dtype=complex)
    rho[0, 0] = 1
    k0 = np.diag([1, np.sqrt(1 - damp)])
    k1 = np.array([[0, np.sqrt(damp)], [0, 0]])
    for op in circ.ops:
        U = _embed(op.matrix(), op.qubits, n)
        rho = U @ rho @ U.conj().T
        for q in op.qubits:
            if depol:
                new = (1 - depol) * rho
                for p in "XYZ":
                    P = _embed(PAULI[p], (q,), n)
                    new += depol / 3 * P @ rho @ P
                rho = new
            if damp:
                K0, K1 = _embed(k0, (q,), n), _embed(k1, (q,), n)
                rho = K0 @ rho @ K0.conj().T + K1 @ rho @ K1.conj().T
    total = 0.0
    for c, ps in PauliSum.parse(obs).terms:
        P = np.eye(1)
        for q in range(n):
            P = np.kron(P, PAULI[ps.get(q, "I")])
        total += c * (1 - 2 * readout) ** len(ps) * np.trace(rho @ P).real
    return total


def _small_circuit(seed):
    c = ql.random_circuit(4, 3, seed=seed)
    return c.cx(0, 3).rzz(0.4, 1, 2)


def test_reference_without_noise_matches_the_state_vector():
    c = _small_circuit(0)
    sv = ql.simulate(c, "Z0 Z3 + X1", method="statevector", device="cpu", dtype=np.complex128).expectation
    assert density_reference(c, "Z0 Z3 + X1") == pytest.approx(sv, abs=1e-12)


@pytest.mark.slow
@pytest.mark.parametrize("noise", [dict(depolarizing=0.05), dict(amplitude_damping=0.08),
                                   dict(depolarizing=0.03, amplitude_damping=0.05, readout_error=0.04)])
@pytest.mark.parametrize("seed", range(2))
def test_trajectories_match_the_density_matrix(noise, seed):
    c, obs = _small_circuit(seed), "Z0 Z3 + 0.5*X1 + Y2"
    exact = density_reference(c, obs, noise.get("depolarizing", 0), noise.get("amplitude_damping", 0),
                              noise.get("readout_error", 0))
    r = ql.simulate(c, obs, method="trajectories", trajectories=400, seed=seed, **noise)
    e = r.exactness
    assert r.plan.method == "trajectories"
    assert e.kind == "estimated" and e.bound is None and e.estimate > 0
    assert abs(r.expectation - exact) <= 4 * e.estimate, (r.expectation, exact, e.estimate)
    assert "400 trajectories" in e.notes
    assert r.info["trajectories"] == 400


def test_amplitude_damping_known_answer():
    """X then four identities, each followed by damping: P(1) = (1 - g)^5."""
    g = 0.1
    c = ql.Circuit(1).x(0)
    for _ in range(4):
        c.append("i", [0])
    r = ql.simulate(c, "Z0", method="trajectories", amplitude_damping=g, trajectories=2000, seed=1)
    exact = 1 - 2 * (1 - g) ** 5
    assert abs(r.expectation - exact) <= 4 * r.exactness.estimate


def test_readout_error_on_expectations_is_exact_and_flips_shots():
    ghz = ql.Circuit(3).h(0).cx(0, 1).cx(1, 2)
    r = ql.simulate(ghz, "Z0 Z1", method="trajectories", readout_error=0.1, trajectories=5, seed=0)
    assert r.expectation == pytest.approx(0.8 ** 2, abs=1e-6)  # no stochastic noise: estimate is 0
    s = ql.simulate(ghz, shots=20000, method="trajectories", readout_error=0.1, trajectories=20, seed=0)
    assert s.exactness.kind == "sampled" and sum(s.counts.values()) == 20000
    p000 = 0.5 * 0.9 ** 3 + 0.5 * 0.1 ** 3
    assert abs(s.counts.get("000", 0) / 20000 - p000) < 0.02
    assert s.counts.get("010", 0) > 0  # single flips appear


def test_seeded_runs_repeat_and_auto_picks_trajectories_for_damping():
    c = _small_circuit(1)
    a = ql.simulate(c, "Z0", method="trajectories", amplitude_damping=0.05, trajectories=50, seed=7)
    b = ql.simulate(c, "Z0", method="trajectories", amplitude_damping=0.05, trajectories=50, seed=7)
    assert a.expectation == b.expectation
    auto = ql.simulate(c, "Z0", amplitude_damping=0.05, trajectories=20, seed=7)
    assert auto.plan.method == "trajectories"
    assert "trajectories" in auto.explain()


def test_trajectories_need_noise_or_say_so():
    with pytest.raises(ValueError, match="noise"):
        ql.simulate(_small_circuit(0), "Z0", method="trajectories")


def _bell():
    c = ql.Circuit(2)
    c.h(0)
    c.cx(0, 1)
    return c


def test_auto_sends_depolarizing_shots_to_trajectories():
    r = ql.simulate(_bell(), shots=200, depolarizing=0.01, seed=3)
    assert r.plan.method == "trajectories" and sum(r.counts.values()) == 200
    assert "chosen by user" not in r.plan.reason


def test_auto_depolarizing_expectation_names_why_pauliprop():
    r = ql.simulate(_bell(), "Z0 Z1", depolarizing=0.2)
    assert r.plan.method == "pauliprop" and r.expectation < 0.9
    assert "chosen by user" not in r.plan.reason and "depolarizing" in r.plan.reason


def test_pauliprop_refuses_shots_with_a_next_step():
    with pytest.raises(ValueError, match="cannot sample.*trajectories"):
        ql.simulate(_bell(), shots=10, depolarizing=0.01, method="pauliprop")


@pytest.mark.parametrize("method", ["statevector", "stabilizer", "mps", "lightcone"])
def test_an_exact_method_refuses_depolarizing_instead_of_ignoring_it(method):
    with pytest.raises(ValueError, match="depolarizing.*pauliprop.*trajectories"):
        ql.simulate(_bell(), "Z0 Z1", depolarizing=0.2, method=method)
