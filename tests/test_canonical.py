"""Canonical circuit text and content hash."""
import math

import numpy as np
import pytest

import qtless as ql
from qtless import qasm
from qtless.circuit import Param


def _param_circuit(theta=0.3, zero=0.0):
    c = ql.Circuit(4)
    c.h(0).cx(0, 1).rz(theta, 2).ry(zero, 3).cp(math.pi / 4, 3, 0)
    c.rzz(Param("gamma", 2.0), 1, 2).rx(Param("beta", -1.0, -0.125), 3).u3(0.1, Param("phi", 1e-05, 3.5), 2.0, 1)
    return c


def test_equal_circuits_hash_equal():
    a, b = _param_circuit(), _param_circuit()
    assert qasm.circuit_hash(a) == qasm.circuit_hash(b)
    # values that compare equal give the same text: -0.0 == 0.0, numpy and int angles
    assert qasm.circuit_hash(_param_circuit(zero=-0.0)) == qasm.circuit_hash(a)
    assert qasm.circuit_hash(_param_circuit(theta=np.float64(0.3))) == qasm.circuit_hash(a)
    c1, c2 = ql.Circuit(1).rz(1, 0), ql.Circuit(1).rz(1.0, 0)
    assert qasm.canonical(c1) == qasm.canonical(c2)


def test_hash_is_a_stable_hex_digest():
    h = qasm.circuit_hash(_param_circuit())
    assert len(h) == 64 and int(h, 16) >= 0
    assert qasm.circuit_hash(_param_circuit()) == h


def test_one_ulp_does_not_collide():
    a = _param_circuit(theta=0.3)
    b = _param_circuit(theta=float(np.nextafter(0.3, 1.0)))
    assert qasm.canonical(a) != qasm.canonical(b)
    assert qasm.circuit_hash(a) != qasm.circuit_hash(b)
    sym = ql.Circuit(1).rz(Param("t", 1.0, 0.5), 0)
    sym2 = ql.Circuit(1).rz(Param("t", 1.0, float(np.nextafter(0.5, 1.0))), 0)
    assert qasm.circuit_hash(sym) != qasm.circuit_hash(sym2)


def test_structure_changes_the_hash():
    a = _param_circuit()
    wider = ql.Circuit(5, list(a.ops))
    swapped = ql.Circuit(4, [a.ops[1], a.ops[0]] + a.ops[2:])
    assert len({qasm.circuit_hash(c) for c in (a, wider, swapped)}) == 3


@pytest.mark.parametrize("seed", range(5))
def test_round_trip_is_exact(seed):
    rng = np.random.default_rng(seed)
    c = ql.random_circuit(6, 5, seed=seed)
    for q in range(6):  # awkward floats: tiny, huge, negative, many digits
        c.rz(float(rng.normal() * 10.0 ** rng.integers(-12, 12)), q)
    c.rx(Param("a", float(rng.normal()), float(rng.normal())), 0).ry(Param("b"), 1).rz(-Param("c"), 2)
    text = qasm.canonical(c)
    back = qasm.parse(text)
    assert back.num_qubits == c.num_qubits and back.ops == c.ops
    assert qasm.canonical(back) == text


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_angles_are_rejected(bad):
    with pytest.raises(ValueError, match="finite"):
        qasm.canonical(ql.Circuit(1).rz(bad, 0))
