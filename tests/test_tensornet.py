"""CuTensorNet contraction for amplitudes and expectation values."""
import numpy as np
import pytest

import qtless as ql

pytestmark = pytest.mark.gpu
tn = pytest.importorskip("qtless.tensornet")


def _sv(circ):
    return ql.StateVector(circ.num_qubits, "cpu", dtype=np.complex128).run(circ)


@pytest.mark.parametrize("seed", range(3))
def test_amplitudes_match_the_state_vector(seed):
    c = ql.random_circuit(10, 6, seed=seed)
    sv = _sv(c)
    rng = np.random.default_rng(seed)
    for b in ["0" * 10] + ["".join(rng.choice(["0", "1"], 10)) for _ in range(4)]:
        assert tn.amplitude(c, b) == pytest.approx(sv.amplitude(b), abs=1e-12)


@pytest.mark.parametrize("obs", ["Z0", "X3 Y4", "0.5 Z1 Z8 - 0.25 X0 X9 + 0.1", "Y2 Z5 X7"])
def test_expectations_match_the_state_vector(obs):
    c = ql.random_circuit(10, 6, seed=7)
    assert tn.expectation(c, obs) == pytest.approx(_sv(c).expectation(obs), abs=1e-12)


def _ghz(n):
    c = ql.Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    return c


def test_44_qubit_ghz():
    c = _ghz(44)
    assert tn.amplitude(c, "0" * 44) == pytest.approx(2 ** -0.5, abs=1e-12)
    assert tn.amplitude(c, "1" * 44) == pytest.approx(2 ** -0.5, abs=1e-12)
    assert tn.amplitude(c, "0" * 43 + "1") == pytest.approx(0, abs=1e-12)
    assert tn.expectation(c, "Z0 Z43") == pytest.approx(1, abs=1e-12)
    assert tn.expectation(c, " ".join(f"X{q}" for q in range(44))) == pytest.approx(1, abs=1e-10)


def test_44_qubits_as_four_blocks_factorise():
    blocks = [ql.random_circuit(11, 5, seed=s) for s in range(4)]
    c = ql.Circuit(44)
    for k, b in enumerate(blocks):
        for op in b.ops:
            c.append(op.name, [q + 11 * k for q in op.qubits], op.params)
    bits = "0110100110110010101001101011100101011001100"[:44].ljust(44, "1")
    want = np.prod([_sv(b).amplitude(bits[11 * k: 11 * k + 11]) for k, b in enumerate(blocks)])
    assert tn.amplitude(c, bits) == pytest.approx(want, rel=1e-10)
    want = _sv(blocks[0]).expectation("Z3") * _sv(blocks[2]).expectation("X5")
    assert tn.expectation(c, "Z3 X27") == pytest.approx(want, abs=1e-12)


def test_symbolic_and_bad_input_are_refused():
    c = ql.Circuit(2)
    c.rx(ql.Param("t"), 0)
    with pytest.raises(ValueError, match="bind"):
        tn.amplitude(c, "00")
    with pytest.raises(ValueError, match="bitstring"):
        tn.amplitude(_ghz(3), "01")


def test_deep_44_qubit_expectation_matches_the_light_cone_state_vector():
    c = ql.random_circuit(44, 8, seed=1)
    want = ql.simulate(c, "Z20 Z21", method="lightcone", device="cpu", dtype=np.complex128).expectation
    assert tn.expectation(c, "Z20 Z21") == pytest.approx(want, abs=1e-10)


def _small_gpu():
    import cupy

    from qtless.device import Device

    return Device("small gpu", cupy, 64 << 20, True)  # 64 MiB: state vectors stop at 22 qubits


def test_planner_routes_wide_cones_to_tensornet_and_slices_to_the_budget():
    from qtless import planner

    c = ql.random_circuit(24, 16, seed=3)
    dev = _small_gpu()
    plan = ql.make_plan(c, ql.PauliSum.parse("Z12 + 0.5 X3 X4"), device=dev, max_bond=4)
    assert plan.method == "tensornet" and plan.exact
    assert plan.details["slices"] > 1  # the 64 MiB budget forces slicing
    assert any(a.startswith("lightcone") for a in plan.alternatives)
    r = ql.simulate(c, "Z12 + 0.5 X3 X4", device=dev, max_bond=4, dtype=np.complex128)
    assert r.plan.method == "tensornet" and r.exactness.kind == "exact"
    want = ql.simulate(c, "Z12 + 0.5 X3 X4", method="lightcone", device="gpu", dtype=np.complex128).expectation
    assert r.expectation == pytest.approx(want, abs=1e-10)
    assert planner.TN_MAX_SECONDS > 0


def test_planner_skips_tensornet_over_the_time_budget(monkeypatch):
    from qtless import planner

    monkeypatch.setattr(planner, "TN_MAX_SECONDS", 0.0)
    plan = ql.make_plan(ql.random_circuit(24, 16, seed=3), ql.PauliSum.parse("Z12"), device=_small_gpu(), max_bond=4)
    assert plan.method == "pauliprop"
    assert any(a.startswith("tensornet: about") for a in plan.alternatives)


def test_no_path_within_the_budget_is_reported_not_raised():
    import cupy

    from qtless.device import Device

    tiny = Device("tiny gpu", cupy, 1 << 20, True)
    plan = ql.make_plan(ql.random_circuit(24, 16, seed=3), ql.PauliSum.parse("Z12"), device=tiny, max_bond=4)
    assert plan.method == "pauliprop"
    assert any(a.startswith("tensornet:") for a in plan.alternatives)


def test_cones_past_the_width_cap_are_not_costed(monkeypatch):
    from qtless import planner, tensornet

    monkeypatch.setattr(planner, "TN_MAX_CONE", 20)
    monkeypatch.setattr(tensornet, "cost", lambda *a, **k: pytest.fail("costed a cone past the cap"))
    plan = ql.make_plan(ql.random_circuit(24, 16, seed=3), ql.PauliSum.parse("Z12"), device=_small_gpu(), max_bond=4)
    assert plan.method == "pauliprop"
    assert "tensornet: widest cone has 24 qubits (> 20" in " ".join(plan.alternatives)
