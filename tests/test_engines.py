"""Every engine is checked against an independent brute-force reference."""
import math

import numpy as np
import pytest

import qtless as ql
from qtless.circuit import Circuit, Param
from qtless.statevector import fuse

ONE_Q = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx"]
ONE_Q_P = ["rx", "ry", "rz", "p"]
TWO_Q = ["cx", "cy", "cz", "swap", "iswap"]
TWO_Q_P = ["rxx", "ryy", "rzz", "crz", "cp"]
CLIFF_1 = ["h", "x", "y", "z", "s", "sdg", "sx"]
CLIFF_2 = ["cx", "cy", "cz", "swap", "iswap"]


def random_any(n, m, seed, three=True):
    rng = np.random.default_rng(seed)
    c = Circuit(n)
    for _ in range(m):
        r = rng.random()
        if r < 0.3:
            c.append(rng.choice(ONE_Q), (int(rng.integers(n)),))
        elif r < 0.5:
            c.append(rng.choice(ONE_Q_P), (int(rng.integers(n)),), (float(rng.uniform(0, 2 * math.pi)),))
        elif r < 0.6:
            c.append("u3", (int(rng.integers(n)),), tuple(float(v) for v in rng.uniform(0, 6, 3)))
        elif r < 0.8:
            a, b = rng.choice(n, 2, replace=False)
            c.append(rng.choice(TWO_Q), (int(a), int(b)))
        elif r < 0.95 or not three or n < 3:
            a, b = rng.choice(n, 2, replace=False)
            c.append(rng.choice(TWO_Q_P), (int(a), int(b)), (float(rng.uniform(0, 6)),))
        else:
            a, b, d = rng.choice(n, 3, replace=False)
            c.append("ccx", (int(a), int(b), int(d)))
    return c


def random_clifford(n, m, seed):
    rng = np.random.default_rng(seed)
    c = Circuit(n)
    for _ in range(m):
        if rng.random() < 0.5:
            c.append(rng.choice(CLIFF_1), (int(rng.integers(n)),))
        elif rng.random() < 0.2:
            c.append("rz", (int(rng.integers(n)),), (math.pi / 2 * int(rng.integers(4)),))
        else:
            a, b = rng.choice(n, 2, replace=False)
            c.append(rng.choice(CLIFF_2), (int(a), int(b)))
    return c


# -- brute-force reference: build the full 2^n x 2^n unitary column by column --
def ref_state(c: Circuit) -> np.ndarray:
    n = c.num_qubits
    psi = np.zeros(2**n, complex)
    psi[0] = 1
    for op in c.ops:
        U = op.matrix()
        k = len(op.qubits)
        new = np.zeros_like(psi)
        for i in range(2**n):
            if psi[i] == 0:
                continue
            bits = [(i >> (n - 1 - q)) & 1 for q in range(n)]
            col = 0
            for q in op.qubits:
                col = (col << 1) | bits[q]
            for row in range(2**k):
                j_bits = list(bits)
                for t, q in enumerate(op.qubits):
                    j_bits[q] = (row >> (k - 1 - t)) & 1
                j = int("".join(map(str, j_bits)), 2)
                new[j] += U[row, col] * psi[i]
        psi = new
    return psi


def ref_expect(psi, obs, n):
    P1 = {"I": np.eye(2), "X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]), "Z": np.diag([1, -1])}
    tot = 0
    for coeff, ps in ql.PauliSum.parse(obs).terms:
        M = np.ones((1, 1))
        for q in range(n):
            M = np.kron(M, P1[ps.get(q, "I")])
        tot += coeff * np.vdot(psi, M @ psi)
    return tot.real


def random_obs(n, rng, terms=3):
    d = {}
    for _ in range(terms):
        s = " ".join(f"{rng.choice(list('XYZ'))}{q}" for q in sorted(rng.choice(n, rng.integers(1, n + 1), replace=False)))
        d[s] = float(rng.normal())
    return d


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("engine", ["inplace", "reshape"])
@pytest.mark.parametrize("max_fuse", [1, 2, 3, 5])
def test_statevector_matches_reference(seed, engine, max_fuse):
    n = 5
    c = random_any(n, 40, seed)
    ref = ref_state(c)
    sv = ql.StateVector(n, "cpu", dtype=np.complex128, engine=engine, max_fuse=max_fuse).run(c)
    assert np.allclose(sv.statevector(), ref, atol=1e-10)


class _CountingXP:
    """numpy, counting arange calls: one per chunk in the chunked kernels."""
    def __init__(self):
        self.aranges = 0

    def __getattr__(self, name):
        return getattr(np, name)

    def arange(self, *a, **k):
        self.aranges += 1
        return np.arange(*a, **k)


def test_inplace_chunking(monkeypatch):
    from qtless import backends as svm

    monkeypatch.setattr(svm, "CHUNK", 4)  # read when a kernel runs, not when it was defined
    xp = _CountingXP()
    psi = np.zeros(1 << 7, dtype=np.complex128); psi[0] = 1
    svm.apply_inplace(psi, np.eye(2), (3,), 7, xp)
    assert xp.aranges == (1 << 6) // 4
    svm.pauli_apply_phase(psi, 0, 1, 0, 7, xp)
    assert xp.aranges == (1 << 6) // 4 + (1 << 7) // 4

    c = random_any(7, 60, 3)
    sv = ql.StateVector(7, "cpu", dtype=np.complex128, engine="inplace").run(c)
    assert np.allclose(sv.statevector(), ref_state(c), atol=1e-10)


def test_fusion_preserves_order_with_disjoint_blocks():
    c = Circuit(4)
    c.h(0); c.h(2); c.cx(0, 1); c.cx(2, 3); c.cx(1, 2); c.t(1); c.cx(0, 3)
    ref = ref_state(c)
    for mf in (2, 3, 4):
        blocks = fuse(c.ops, mf)
        assert all(len(q) <= max(mf, 2) for q, _ in blocks)
        sv = ql.StateVector(4, "cpu", dtype=np.complex128, max_fuse=mf).run(c)
        assert np.allclose(sv.statevector(), ref)


@pytest.mark.parametrize("seed", range(4))
def test_expectation_statevector(seed):
    rng = np.random.default_rng(seed)
    n = 5
    c = random_any(n, 30, seed)
    obs = random_obs(n, rng)
    sv = ql.StateVector(n, "cpu", dtype=np.complex128).run(c)
    assert sv.expectation(obs) == pytest.approx(ref_expect(ref_state(c), obs, n), abs=1e-10)


@pytest.mark.parametrize("seed", range(10))
def test_stabilizer_matches_statevector(seed):
    rng = np.random.default_rng(seed)
    n = 6
    c = random_clifford(n, 60, seed)
    assert ql.is_clifford(c)
    st = ql.Stabilizer(n).run(c)
    psi = ref_state(c)
    for _ in range(10):
        obs = random_obs(n, rng, terms=1)
        assert st.expectation(obs) == pytest.approx(ref_expect(psi, obs, n), abs=1e-9)
    # samples must lie in the support of the state
    for bits in st.sample(20):
        assert abs(psi[int(bits, 2)]) > 1e-9


def test_stabilizer_large():
    n = 500
    c = Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    st = ql.Stabilizer(n).run(c)
    assert st.expectation({f"Z0 Z{n-1}": 1}) == 1
    assert st.expectation(" ".join(f"X{q}" for q in range(n))) == 1
    assert st.expectation("Z7") == 0
    s = st.sample(3)
    assert set(s) <= {"0" * n, "1" * n}


@pytest.mark.parametrize("seed", range(5))
def test_mps_exact_matches_statevector(seed):
    rng = np.random.default_rng(seed)
    n = 7
    c = random_any(n, 50, seed)
    psi = ref_state(c)
    m = ql.MPS(n, max_bond=128).run(c)
    assert m.discarded < 1e-12
    for i in rng.choice(2**n, 8):
        bits = format(int(i), f"0{n}b")
        assert m.amplitude(bits) == pytest.approx(psi[i], abs=1e-9)
    obs = random_obs(n, rng)
    assert m.expectation(obs) == pytest.approx(ref_expect(psi, obs, n), abs=1e-9)


def test_mps_sampling_distribution():
    n = 5
    c = random_any(n, 30, 11, three=False)
    p = np.abs(ref_state(c)) ** 2
    counts = ql.MPS(n).run(c).sample(20000, seed=0)
    emp = np.zeros(2**n)
    for b, k in counts.items():
        emp[int(b, 2)] = k / 20000
    assert np.abs(emp - p).sum() < 0.05


def test_mps_truncation_reports_error():
    c = ql.random_circuit(12, 10, seed=0)
    m = ql.MPS(12, max_bond=4).run(c)
    assert 0 < m.discarded and m.fidelity_estimate < 1


@pytest.mark.parametrize("seed", range(6))
def test_pauliprop_exact_without_truncation(seed):
    rng = np.random.default_rng(seed)
    n = 6
    c = random_any(n, 40, seed)
    obs = random_obs(n, rng)
    r = ql.PauliPropagator(n, min_coeff=0.0).expectation(c, obs)
    assert r.error_bound == 0
    assert r.value == pytest.approx(ref_expect(ref_state(c), obs, n), abs=1e-9)


def test_pauliprop_error_bound_holds():
    n = 8
    c = ql.random_circuit(n, 8, seed=2)
    obs = {"Z3 Z4": 1.0, "X0": 0.5}
    exact = ref_expect(ref_state(c), obs, n)
    for mc in (1e-1, 1e-2, 1e-3):
        r = ql.PauliPropagator(n, min_coeff=mc).expectation(c, obs)
        assert abs(r.value - exact) <= r.error_bound + 1e-12


def test_pauliprop_wide_words():
    # 130 qubits spans three uint64 words; Clifford + a rotation per qubit, checked by light cone
    n = 130
    c = Circuit(n)
    for q in range(n):
        c.ry(0.3 + 0.01 * q, q)
    for start in (0, 1):
        for q in range(start, n - 1, 2):
            c.cz(q, q + 1)
    for q in range(n):
        c.rx(0.2, q)
    obs = {"Z64 Z65": 1.0, "X127": 1.0}
    pp = ql.PauliPropagator(n, min_coeff=0).expectation(c, obs)
    lc = ql.simulate(c, obs, method="lightcone", dtype=np.complex128)
    assert pp.value == pytest.approx(lc.expectation, abs=1e-9)


def _density_ref(c, p, obs):
    n = c.num_qubits
    psi = np.zeros(2**n, complex); psi[0] = 1
    rho = np.outer(psi, psi.conj())
    P1 = [np.array([[0, 1], [1, 0]]), np.array([[0, -1j], [1j, 0]]), np.diag([1, -1])]

    for op in c.ops:
        Uf = _full_unitary(op, n)
        rho = Uf @ rho @ Uf.conj().T
        for q in op.qubits:
            new = (1 - p) * rho
            for P in P1:
                Pf = _embed1(P, q, n)
                new += p / 3 * Pf @ rho @ Pf.conj().T
            rho = new
    tot = 0
    for coeff, ps in ql.PauliSum.parse(obs).terms:
        M = np.ones((1, 1))
        for q in range(n):
            M = np.kron(M, {"I": np.eye(2), "X": P1[0], "Y": P1[1], "Z": P1[2]}[ps.get(q, "I")])
        tot += coeff * np.trace(M @ rho)
    return tot.real


def _full_unitary(op, n):
    M = np.zeros((2**n, 2**n), complex)
    for i in range(2**n):
        c = Circuit(n)
        for q in range(n):
            if (i >> (n - 1 - q)) & 1:
                c.x(q)
        c.ops.append(op)
        M[:, i] = ref_state(c)
    return M


def _embed1(P, q, n):
    M = np.ones((1, 1))
    for j in range(n):
        M = np.kron(M, P if j == q else np.eye(2))
    return M


def test_pauliprop_depolarizing_matches_density_matrix():
    n = 4
    c = random_any(n, 15, 5, three=False)
    obs = {"Z0 Z1": 1.0, "X2": 0.7, "Y3 Z0": -0.4}
    p = 0.02
    exact = _density_ref(c, p, obs)
    r = ql.PauliPropagator(n, min_coeff=0.0, depolarizing=p).expectation(c, obs)
    assert r.value == pytest.approx(exact, abs=1e-9)


def test_lightcone_is_exact():
    n = 9
    c = ql.random_circuit(n, 3, seed=4)
    obs = {"Z4": 1.0, "X0 X1": 0.3}
    sub, order = ql.lightcone(c, [4])
    assert sub.num_qubits < n
    r = ql.simulate(c, obs, method="lightcone", dtype=np.complex128)
    assert r.expectation == pytest.approx(ref_expect(ref_state(c), obs, n), abs=1e-9)


ENGINES = [("cpu", "inplace"), ("cpu", "reshape"),
           pytest.param("gpu", "custatevec", marks=pytest.mark.gpu)]


@pytest.mark.parametrize("dev,eng", ENGINES)
def test_adjoint_gradient_matches_finite_difference(dev, eng):
    n = 4
    a, b, g = Param("a"), Param("b"), Param("g")
    c = Circuit(n)
    for q in range(n):
        c.ry(a * 0.5 + 0.1 * q, q)
    for q in range(n - 1):
        c.rzz(2 * g, q, q + 1)
        c.crz(b, q + 1, q)
    for q in range(n):
        c.rx(-b, q)
        c.p(a, q)
    c.cx(0, 3)
    obs = {"Z0 Z1": 1.0, "X2": 0.5, "Y3": -0.25}
    vals = {"a": 0.37, "b": -1.1, "g": 0.8}
    sv = ql.StateVector(n, dev, engine=eng, dtype=np.complex128)
    val, grad = sv.gradient(c, obs, vals)
    eps = 1e-6
    for k in vals:
        up = dict(vals); up[k] += eps
        dn = dict(vals); dn[k] -= eps
        fd = (ql.StateVector(n, dev, engine=eng, dtype=np.complex128).run(c, up).expectation(obs)
              - ql.StateVector(n, dev, engine=eng, dtype=np.complex128).run(c, dn).expectation(obs)) / (2 * eps)
        assert grad[k] == pytest.approx(fd, abs=1e-6)


@pytest.mark.parametrize("dev,eng", ENGINES)
def test_batched_parameters_match_loop(dev, eng):
    n = 4
    t = Param("t")
    c = Circuit(n)
    for q in range(n):
        c.h(q)
    for q in range(n - 1):
        c.rzz(t, q, q + 1)
    for q in range(n):
        c.rx(t * 0.5, q)
    ts = np.linspace(0, 3, 7)
    sv = ql.StateVector(n, dev, engine=eng, dtype=np.complex128, batch=len(ts)).run(c, {"t": ts})
    batched = sv.expectation("Z0 Z1")
    loop = [ql.StateVector(n, dev, engine=eng, dtype=np.complex128).run(c, {"t": v}).expectation("Z0 Z1") for v in ts]
    assert np.allclose(batched, loop)
    # batched gradients too
    _, g = ql.StateVector(n, dev, engine=eng, dtype=np.complex128, batch=len(ts)).gradient(c, "Z0 Z1", {"t": ts})
    _, g3 = ql.StateVector(n, dev, engine=eng, dtype=np.complex128).gradient(c, "Z0 Z1", {"t": ts[3]})
    assert g["t"][3] == pytest.approx(g3["t"])


def test_planner_choices():
    ghz = Circuit(200); ghz.h(0)
    for q in range(199):
        ghz.cx(q, q + 1)
    assert ql.make_plan(ghz, ql.PauliSum.parse("Z0 Z199")).method == "stabilizer"
    small = ql.random_circuit(10, 5)
    assert ql.make_plan(small, ql.PauliSum.parse("Z0"), device="rtx4090").method == "statevector"
    wide_shallow = ql.random_circuit(60, 4)
    assert ql.make_plan(wide_shallow, ql.PauliSum.parse("Z30"), device="rtx4090").method == "lightcone"
    wide_deep = ql.random_circuit(60, 40)
    p = ql.make_plan(wide_deep, ql.PauliSum.parse("Z30"), device="rtx4090")
    assert p.method == "pauliprop" and not p.exact
    chain = Circuit(100)
    for q in range(100):
        chain.ry(0.3, q)
    for q in range(99):
        chain.cz(q, q + 1)
    assert ql.make_plan(chain, None, shots=10, device="rtx4090").method == "mps"
    assert ql.get_device("rtx4090").max_statevector_qubits() == 31
    assert ql.get_device("rtx4060ti").max_statevector_qubits() == 30


@pytest.mark.parametrize("seed", range(4))
def test_stabilizer_sampling_distribution(seed):
    n = 5
    c = random_clifford(n, 40, seed + 100)
    p = np.abs(ref_state(c)) ** 2
    counts = ql.Stabilizer(n, seed=seed).run(c).sample(8000)
    emp = np.zeros(2**n)
    for b, k in counts.items():
        emp[int(b, 2)] = k / 8000
    assert np.abs(emp - p).sum() < 0.08


def test_auto_engine_on_cpu_and_plan_text():
    from qtless.device import get_device
    from qtless.planner import make_plan

    dev = get_device("cpu")
    assert ql.StateVector(4, dev).engine == "reshape"
    plan = make_plan(ql.random_circuit(8, 3, seed=1), None, None, dev)
    assert "reshape" in plan.explain()


@pytest.mark.slow
@pytest.mark.parametrize("chi", [2, 4, 8])
@pytest.mark.parametrize("which", ["random", "kicked"])
def test_mps_fidelity_lower_bound_holds(chi, which):
    from qtless import examples

    n = 10
    c = ql.random_circuit(n, 8, seed=chi) if which == "random" else examples.kicked_ising(1, n, 6, 0.7)
    psi = ref_state(c)
    m = ql.MPS(n, max_bond=chi, device="cpu").run(c)
    approx = m.A[0].reshape(2, -1)
    for a in m.A[1:]:
        approx = np.tensordot(approx, a, axes=(1, 0)).reshape(-1, a.shape[2])
    approx = approx.reshape(-1)
    f_true = abs(np.vdot(psi, approx)) ** 2
    assert m.norm_error > 0 and m.angle_error > 0
    assert m.fidelity_lower_bound <= f_true + 1e-12
    # the projective-angle form is never looser than the chordal one it replaced
    d2 = m.norm_error ** 2
    assert m.fidelity_lower_bound >= ((1 - d2 / 2) ** 2 if d2 < 2 else 0.0) - 1e-12


def test_pauliprop_drops_account_for_the_whole_error():
    from qtless.circuit import decompose_to_2q
    from qtless.pauliprop import PauliPropagator

    n = 8
    c = decompose_to_2q(ql.random_circuit(n, 5, seed=4))
    obs = {"Z3 Z4": 1.0, "X2": 0.5}
    drops = []
    pp = PauliPropagator(n, min_coeff=3e-2, on_drop=lambda step, X, Z, k: drops.append((step, X, Z, k)))
    r = pp.expectation(c, obs)
    assert drops and r.error_bound > 0

    k = np.arange(1 << n)

    def pauli_expect(psi, x, z):
        # P|k> = i^ny (-1)^popcount(k & zmask) |k ^ xmask>, qubit q at bit n-1-q
        xm = zm = ny = 0
        for q in range(n):
            xb, zb = (int(x[q >> 6]) >> (q & 63)) & 1, (int(z[q >> 6]) >> (q & 63)) & 1
            xm |= xb << (n - 1 - q)
            zm |= zb << (n - 1 - q)
            ny += xb & zb
        sign = 1 - 2 * (np.bitwise_count(k & zm).astype(np.int64) & 1)
        return float(((1j ** ny) * np.vdot(psi[k ^ xm], sign * psi)).real)

    attributed = 0.0
    for step, X, Z, coeffs in drops:
        prefix = Circuit(n)
        prefix.ops = list(c.ops[:step])
        psi = ref_state(prefix)
        attributed += sum(coeff * pauli_expect(psi, x, z) for x, z, coeff in zip(X, Z, coeffs))
    exact = ref_expect(ref_state(c), obs, n)
    assert attributed == pytest.approx(exact - r.value, abs=1e-9)
    assert abs(exact - r.value) <= r.error_bound


def test_inplace_is_the_low_memory_fallback(monkeypatch):
    """Without cuStateVec, auto picks reshape (faster) while its 2x state fits, on GPU and CPU
    alike, and the in-place engine only when it does not."""
    from qtless import statevector
    from qtless.device import Device

    monkeypatch.setattr(statevector, "custatevec_usable", lambda: False)
    for gpu in (False, True):
        roomy = Device("d", np, 1 << 30, gpu)
        tight = Device("d", np, 3 * (1 << 20) * 8, gpu)  # 1 state of 2^20 complex64 fits, 2 + headroom do not
        assert statevector.default_engine(roomy, 20) == "reshape"
        assert statevector.default_engine(tight, 20) == "inplace"


def _diag_heavy_circuit(n, depth, seed):
    rng = np.random.default_rng(seed)
    c = ql.Circuit(n)
    for _ in range(depth):
        for q in range(n):
            g = rng.choice(["h", "rx", "rz", "s", "t", "p", "rz"])
            c.append(g, [q], [float(rng.uniform(0, 6.28))] if g in ("rx", "rz", "p") else [])
        for q in range(int(rng.integers(0, 2)), n - 1, 2):
            g = rng.choice(["cz", "rzz", "cp", "crz", "cx"])
            c.append(g, [q, q + 1], [] if g in ("cz", "cx") else [float(rng.uniform(0, 6.28))])
    return c


def test_lightcone_skips_diagonal_gates_that_commute():
    """A ZZ layer after the last H commutes with Z observables, so the cone stays put."""
    from qtless.circuit import lightcone

    n = 8
    c = ql.Circuit(n)
    for q in range(n):
        c.h(q)
    for q in range(n - 1):
        c.rzz(0.4, q, q + 1)
    sub, order = lightcone(c, {3: "Z"})
    assert order == [3] and [op.name for op in sub.ops] == ["h"]
    # X does not commute with the ZZ layer, so its cone still grows
    sub, order = lightcone(c, {3: "X"})
    assert order == [2, 3, 4]
    # plain qubit lists keep the old, gate-order cone
    assert lightcone(c, [3])[1] == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("seed", range(6))
def test_commutation_aware_lightcone_is_exact(seed):
    c = _diag_heavy_circuit(10, 4, seed)
    for obs in ("Z4", "Z2 Z7", "X5", "Y3 Z4", "0.5*Z0 + X9 + Z5 Z6"):
        lc = ql.simulate(c, obs, method="lightcone", device="cpu", dtype=np.complex128).expectation
        sv = ql.simulate(c, obs, method="statevector", device="cpu", dtype=np.complex128).expectation
        assert lc == pytest.approx(sv, abs=1e-10), (seed, obs)


def test_lightcone_terms_on_the_same_qubits_do_not_share_a_cone():
    """Z and X on one qubit can keep different gates; simulate must not reuse one state for both."""
    c = ql.Circuit(2).h(0).rz(0.9, 0).h(1).rx(0.3, 1)  # Z0's cone is [h], X0's is [h, rz], both on qubit 0
    for obs in ("Z0 + X0", "X0 + Z0"):
        lc = ql.simulate(c, obs, method="lightcone", device="cpu", dtype=np.complex128).expectation
        sv = ql.simulate(c, obs, method="statevector", device="cpu", dtype=np.complex128).expectation
        assert lc == pytest.approx(sv, abs=1e-12)


def test_commutation_aware_lightcone_on_qaoa_and_kicked_ising():
    from qtless import examples

    qaoa = examples.qaoa(14, 2)
    qaoa = qaoa.bind({p: 0.3 + 0.1 * i for i, p in enumerate(qaoa.parameters)})
    for c, obs in ((qaoa, "Z3 Z4"), (examples.kicked_ising(4, 4, 3, 0.4), "Z5"), (examples.kicked_ising(1, 14, 4, 0.7), "Z7 + X6")):
        lc = ql.simulate(c, obs, method="lightcone", device="cpu", dtype=np.complex128).expectation
        sv = ql.simulate(c, obs, method="statevector", device="cpu", dtype=np.complex128).expectation
        assert lc == pytest.approx(sv, abs=1e-10), obs
    assert ql.circuit.lightcone(qaoa, {3: "Z", 4: "Z"})[0].num_qubits <= 6
