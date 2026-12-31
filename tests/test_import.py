"""OpenQASM 3 basics and Qiskit circuit import."""
import math

import numpy as np
import pytest

import qtless as ql
from qtless import qasm
from qtless.circuit import Param

QASM3 = """OPENQASM 3.0;
include "stdgates.inc";
input float[64] gamma;
gate rzz(p0) _gate_q_0, _gate_q_1 {
  cx _gate_q_0, _gate_q_1;
  rz(p0) _gate_q_1;
  cx _gate_q_0, _gate_q_1;
}
bit[3] c;
qubit[3] q;
qubit anc;
h q[0];
cx q[0], q[1];
rzz(0.5 + 2*gamma) q[1], q[2];
U(0.1, 0.2, π/4) q[2];
phase(tau/8) anc;
sx q[1];
barrier q;
c[0] = measure q[0];
c = measure q;
measure anc;
"""


def test_qasm3_declarations_gates_and_measurements():
    c = qasm.parse(QASM3)
    assert c.num_qubits == 4
    assert [(o.name, o.qubits) for o in c.ops] == [
        ("h", (0,)), ("cx", (0, 1)), ("rzz", (1, 2)), ("u3", (2,)), ("p", (3,)), ("sx", (1,))]
    assert c.ops[2].params == (Param("gamma", 2.0, 0.5),)
    assert c.ops[3].params == (0.1, 0.2, math.pi / 4)
    assert c.ops[4].params == (pytest.approx(math.pi / 4),)


def test_qasm2_still_parses_and_round_trips():
    c = ql.random_circuit(4, 3, seed=2)
    assert qasm.parse(qasm.dumps(c)).ops == c.ops


@pytest.mark.parametrize("src, msg", [
    ("qubit[2] q;\ngate foo a, b { cx a, b; }\nfoo q[0], q[1];", "line 2: custom gate"),
    ("qubit[2] q;\nctrl @ x q[0], q[1];", "line 2: gate modifiers"),
    ("qubit[2] q;\nconst float x = 0.5;", "line 2: 'const'"),
    ("qubit[2] q;\nfor int i in [0:1] { h q[i]; }", "line 2: 'for'"),
])
def test_qasm3_unsupported_constructs_name_the_line(src, msg):
    with pytest.raises(qasm.QasmError, match=msg):
        qasm.parse(src)


def _expect(qc, label_by_qubit):
    """<P> from qiskit's own statevector; label_by_qubit maps qubit index -> Pauli letter."""
    from qiskit.quantum_info import SparsePauliOp, Statevector

    n = qc.num_qubits
    label = "".join(label_by_qubit.get(q, "I") for q in reversed(range(n)))  # qiskit: qubit 0 last
    return float(np.real(Statevector(qc).expectation_value(SparsePauliOp(label))))


def _sample_qiskit_circuit():
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(4)
    qc.h(0); qc.cx(0, 1); qc.ry(0.4, 2); qc.rzz(0.7, 1, 2); qc.u(0.1, 0.2, 0.3, 3)
    qc.cswap(0, 2, 3); qc.ch(1, 3); qc.sxdg(2); qc.rx(-1.1, 0); qc.cp(0.9, 3, 0); qc.iswap(1, 3)
    return qc


def test_from_qiskit_keeps_qubit_labels_and_expectations():
    pytest.importorskip("qiskit")
    qc = _sample_qiskit_circuit()
    c = ql.from_qiskit(qc)
    assert c.num_qubits == 4
    for obs in ({0: "Z"}, {1: "X", 3: "Y"}, {0: "Z", 2: "Z"}, {2: "X", 3: "Z"}):
        text = " ".join(f"{p}{q}" for q, p in obs.items())
        got = ql.simulate(c, text, device="cpu", dtype=np.complex128).expectation
        assert got == pytest.approx(_expect(qc, obs), abs=1e-9), text


def test_from_qiskit_maps_linear_parameters_and_refuses_the_rest():
    pytest.importorskip("qiskit")
    from qiskit import QuantumCircuit
    from qiskit.circuit import Parameter

    a, b = Parameter("a"), Parameter("b")
    qc = QuantumCircuit(2)
    qc.rx(2 * a + 0.5, 0); qc.rzz(-a, 0, 1)
    c = ql.from_qiskit(qc)
    assert c.ops[0].params == (Param("a", 2.0, 0.5),)
    assert c.ops[1].params == (Param("a", -1.0, 0.0),)
    bad = QuantumCircuit(1); bad.rx(a * b, 0)
    with pytest.raises(ValueError, match="one parameter"):
        ql.from_qiskit(bad)
    sq = QuantumCircuit(1); sq.rx(a * a, 0)
    with pytest.raises(ValueError, match="linear"):
        ql.from_qiskit(sq)


def test_from_qiskit_skips_measure_and_barrier_but_refuses_midcircuit_resets():
    pytest.importorskip("qiskit")
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(2, 2)
    qc.h(0); qc.barrier(); qc.cx(0, 1); qc.measure([0, 1], [0, 1])
    assert [o.name for o in ql.from_qiskit(qc).ops] == ["h", "cx"]
    r = QuantumCircuit(1); r.h(0); r.reset(0)
    with pytest.raises(ValueError, match="reset"):
        ql.from_qiskit(r)


def test_qiskit_qasm3_export_parses():
    pytest.importorskip("qiskit")
    from qiskit import qasm3

    qc = _sample_qiskit_circuit()
    c = qasm.parse(qasm3.dumps(qc.decompose(["cswap", "ch", "iswap", "sxdg"])))
    got = ql.simulate(c, "X1 Y3", device="cpu", dtype=np.complex128).expectation
    assert got == pytest.approx(_expect(qc, {1: "X", 3: "Y"}), abs=1e-9)
