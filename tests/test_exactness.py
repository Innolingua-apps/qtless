"""Every simulate() result carries a Result.exactness that matches what the method did."""
import math

import numpy as np
import pytest

import qtless as ql
from qtless.api import Exactness
from qtless.web_routes import sim


def ghz(n):
    c = ql.Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    return c


def test_exact_methods():
    c = ql.random_circuit(6, 4, seed=1)
    for method in ("statevector", "lightcone"):
        r = ql.simulate(c, "Z0 Z1", method=method, device="cpu")
        e = r.exactness
        assert isinstance(e, Exactness)
        assert (e.kind, e.bound, e.estimate, e.confidence) == ("exact", 0.0, None, 1.0)
        assert e.notes
        assert r.error_bound == 0.0 and r.fidelity == 1.0
    r = ql.simulate(ghz(5), "Z0 Z4", device="cpu")
    assert r.plan.method == "stabilizer" and r.exactness.kind == "exact"


def test_pauliprop_bound_is_rigorous():
    c = ql.random_circuit(8, 8, seed=2)
    exact = ql.simulate(c, "Z3 Z4", method="statevector", device="cpu", dtype=np.complex128).expectation
    r = ql.simulate(c, "Z3 Z4", method="pauliprop", min_coeff=1e-2, device="cpu")
    e = r.exactness
    assert e.kind == "bounded" and e.bound > 0 and e.confidence == 1.0
    assert abs(r.expectation - exact) <= e.bound + 1e-9
    assert r.error_bound == e.bound
    r0 = ql.simulate(c, "Z3 Z4", method="pauliprop", min_coeff=0.0, device="cpu")
    assert r0.exactness.kind == "exact" and r0.exactness.bound == 0.0


def test_mps_truncation_is_bounded():
    c = ql.random_circuit(12, 10, seed=0)
    exact = ql.simulate(c, "Z0 Z1", method="statevector", device="cpu", dtype=np.complex128).expectation
    r = ql.simulate(c, "Z0 Z1", method="mps", max_bond=4, device="cpu")
    e = r.exactness
    assert e.kind == "bounded" and e.confidence == 1.0
    assert abs(r.expectation - exact) <= e.bound
    assert 0 < e.estimate <= e.bound and 0 < e.fidelity < 1
    assert r.error_bound == e.bound and r.fidelity == e.fidelity
    r1 = ql.simulate(ql.random_circuit(6, 3, seed=0), "Z0", method="mps", device="cpu")
    assert r1.exactness.kind == "exact" and r1.exactness.fidelity == 1.0


def test_shots_only_are_sampled():
    r = ql.simulate(ghz(3), shots=400, method="statevector", device="cpu", seed=1)
    e = r.exactness
    assert e.kind == "sampled" and e.bound is None
    assert e.estimate == pytest.approx(0.5 / math.sqrt(400))
    assert "400" in e.notes


def test_expectation_with_shots_mentions_the_samples():
    r = ql.simulate(ghz(3), "Z0", shots=100, method="statevector", device="cpu", seed=1)
    assert r.exactness.kind == "exact" and "100" in r.exactness.notes


def test_repr_and_web_show_it():
    r = ql.simulate(ql.random_circuit(8, 8, seed=2), "Z3", method="pauliprop", min_coeff=1e-2, device="cpu")
    assert "bounded" in repr(r)
    out = sim.api_run({"qasm": "qreg q[2]; h q[0]; cx q[0],q[1];", "observable": "Z0 Z1"})
    assert out["exactness"]["kind"] == "exact" and out["exactness"]["notes"]
    assert set(out["exactness"]) == {"kind", "bound", "estimate", "confidence", "fidelity", "notes", "informative"}


def test_explain_exact_result():
    text = ql.simulate(ql.random_circuit(6, 4, seed=1), "Z0", device="cpu").explain()
    assert text.startswith("Qtless simulated the full state vector")
    assert "Why:" in text and "How exact:" in text
    assert "already exact" in text


def test_explain_approximate_results_say_how_to_make_them_exact():
    c = ql.random_circuit(8, 8, seed=2)
    pp = ql.simulate(c, "Z3", method="pauliprop", min_coeff=1e-2, device="cpu").explain()
    assert "Pauli propagation" in pp and "min_coeff" in pp and "To make it exact:" in pp
    mps = ql.simulate(ql.random_circuit(12, 10, seed=0), "Z0", method="mps", max_bond=4, device="cpu").explain()
    assert "max_bond" in mps and "at least" in mps
    shots = ql.simulate(ghz(3), shots=100, method="statevector", device="cpu", seed=1).explain()
    assert "100 samples" in shots and "observable" in shots


def test_explain_lists_what_was_ruled_out():
    r = ql.simulate(ql.random_circuit(40, 3, seed=0), "Z20", device="rtx4090")
    assert r.plan.method == "lightcone"
    assert "Ruled out:" in r.explain() and "statevector" in r.explain()


def test_pauliprop_estimate_is_l2_of_dropped_coefficients():
    c = ql.random_circuit(8, 8, seed=2)
    drops = []
    pp = ql.PauliPropagator(8, min_coeff=1e-2, on_drop=lambda s, X, Z, cs: drops.append(cs.copy()))
    r = pp.expectation(c, "Z3 Z4")
    l2 = float(np.sqrt(sum((d ** 2).sum() for d in drops)))
    assert r.error_estimate == pytest.approx(l2)
    exact = ql.simulate(c, "Z3 Z4", method="statevector", device="cpu", dtype=np.complex128).expectation
    e = ql.simulate(c, "Z3 Z4", method="pauliprop", min_coeff=1e-2, device="cpu").exactness
    assert e.kind == "bounded" and e.confidence == 1.0
    assert e.estimate == pytest.approx(l2) and 0 < e.estimate < e.bound
    assert abs(r.value - exact) <= e.estimate
    assert "estimate" in e.notes
    r0 = ql.simulate(c, "Z3 Z4", method="pauliprop", min_coeff=0.0, device="cpu")
    assert r0.exactness.estimate is None


def test_explain_quotes_the_estimate_when_the_bound_rules_nothing_out():
    r = ql.simulate(ql.random_circuit(10, 12, seed=0), "Z4 Z5", method="pauliprop", min_coeff=5e-2, device="cpu")
    e = r.exactness
    assert e.bound >= 1.0, "case no longer exercises a useless bound"
    assert "rules nothing out" in e.notes
    text = r.explain()
    assert f"{e.estimate:.2g}" in text and "not guaranteed" in text
    assert "~±" in repr(r)


# -- validation suite: known answers for every method -------------------------------
# Each case: the reported bound must contain the true error; the pauliprop L2 estimate must
# meet its stated coverage (docs/pauliprop_error_estimates.md: every measured case).

def _exact(c, obs):
    return ql.simulate(c, obs, method="statevector", device="cpu", dtype=np.complex128).expectation


def _clifford_t(n, depth, seed):
    rng = np.random.default_rng(seed)
    c = ql.Circuit(n)
    for _ in range(depth):
        for q in range(n):
            getattr(c, rng.choice(["h", "s", "t", "h"]))(q)
        for q in range(int(rng.integers(0, 2)), n - 1, 2):
            c.cx(q, q + 1)
    return c


@pytest.mark.slow
def test_validation_exact_methods_match_known_answers():
    from qtless.examples import ghz
    r = ql.simulate(ghz(24), "Z0 Z23", device="cpu")
    assert r.plan.method == "stabilizer" and r.exactness.kind == "exact" and r.expectation == pytest.approx(1.0)
    # QFT of |0..0> is the uniform superposition: <X_q> = 1 on every qubit
    qft = ql.Circuit(12)
    for j in range(12):
        qft.h(j)
        for k in range(j + 1, 12):
            qft.cp(math.pi / 2 ** (k - j), k, j)
    r = ql.simulate(qft, "X0 + X5 + X11", method="statevector", device="cpu", dtype=np.complex128)
    assert r.exactness.kind == "exact" and r.expectation == pytest.approx(3.0, abs=1e-9)
    c = ql.random_circuit(16, 3, seed=7)
    r = ql.simulate(c, "Z8", method="lightcone", device="cpu")
    assert r.exactness.kind == "exact" and r.expectation == pytest.approx(_exact(c, "Z8"), abs=1e-5)


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(4))
def test_validation_mps_bound_contains_error(seed):
    c = _clifford_t(14, 10, seed)
    exact = _exact(c, "Z6 Z7")
    for bond in (2, 4, 8):
        e = ql.simulate(c, "Z6 Z7", method="mps", max_bond=bond, device="cpu").exactness
        r = ql.simulate(c, "Z6 Z7", method="mps", max_bond=bond, device="cpu").expectation
        assert e.confidence == 1.0
        assert abs(r - exact) <= e.bound + 1e-9, (bond, r, exact, e)


def _pauliprop_cases():
    from qtless.examples import kicked_ising
    for theta in (0.3, 0.5, 0.7, 0.9):
        yield kicked_ising(1, 16, 5, theta), "Z8"
        yield kicked_ising(4, 4, 4, theta), "Z5"
    for seed in range(6):
        yield ql.random_circuit(16, 4 + seed % 3, seed=seed), "Z7 Z8 + 0.5*X6"
        yield _clifford_t(16, 12, seed), "Z7 Z8 + X3"


@pytest.mark.slow
def test_validation_pauliprop_bound_and_estimate_coverage():
    hits = total = 0
    for c, obs in _pauliprop_cases():
        exact = _exact(c, obs)
        for d in (1e-2, 1e-3):
            r = ql.simulate(c, obs, method="pauliprop", min_coeff=d, device="cpu")
            err, e = abs(r.expectation - exact), r.exactness
            assert err <= e.bound + 1e-9, (obs, d, err, e)
            if e.kind == "bounded" and err > 1e-12:
                total += 1
                hits += err <= e.estimate
    assert total >= 20
    assert hits / total >= 0.95, f"L2 estimate covered {hits}/{total}"


@pytest.mark.slow
def test_validation_sampled_frequencies_within_stated_error():
    from qtless.examples import ghz
    r = ql.simulate(ghz(10), shots=4000, method="statevector", device="cpu", seed=3)
    e = r.exactness
    assert e.kind == "sampled"
    for key in ("0" * 10, "1" * 10):
        assert abs(r.counts.get(key, 0) / 4000 - 0.5) <= 4 * e.estimate
