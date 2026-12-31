"""Import from Qiskit. qiskit is optional and imported only when called.

Qubit labels are kept: qiskit qubit i is qtless qubit i, so "Z0" means the same qubit in both.
The two libraries order basis states differently (qiskit is little-endian, qtless puts qubit 0
first), so a state vector index or a counts bitstring reads reversed between them.
"""
from __future__ import annotations

from .circuit import Circuit, Param
from .gates import GATES

_NAMES = {"u": "u3", "u1": "p", "id": "i", "cnot": "cx", "toffoli": "ccx"}
_SKIP = {"measure", "barrier", "delay"}


def from_qiskit(qc) -> Circuit:
    """A qtless Circuit from a qiskit QuantumCircuit. Gates qtless lacks are first rewritten by
    qiskit's transpiler (optimization_level=0) into ones it has; parameters must be linear in a
    single qiskit Parameter. Measurements, barriers and the global phase are dropped."""
    supported = set(GATES) | set(_NAMES)
    if any(ins.operation.name not in supported | _SKIP for ins in qc.data):
        from qiskit import transpile
        from qiskit.circuit.library import get_standard_gate_name_mapping

        known = get_standard_gate_name_mapping()
        basis = sorted(n for n in supported | _SKIP | {"reset"} if n in known)
        qc = transpile(qc, basis_gates=basis, optimization_level=0)
    c = Circuit(qc.num_qubits)
    for ins in qc.data:
        op = ins.operation
        if op.name in _SKIP:
            continue
        if op.name == "reset":
            raise ValueError("reset is not supported: qtless circuits are unitary")
        if getattr(op, "condition", None) is not None:
            raise ValueError(f"classically conditioned {op.name} is not supported")
        qs = [qc.find_bit(q).index for q in ins.qubits]
        c.append(_NAMES.get(op.name, op.name), qs, [_param(p, op.name) for p in op.params])
    return c


def _param(p, gate: str):
    params = getattr(p, "parameters", None)
    if not params:
        return float(p)
    if len(params) != 1:
        raise ValueError(f"{gate} angle {p} depends on more than one parameter; bind all but one")
    (sym,) = params
    f = lambda v: float(p.bind({sym: v}))  # noqa: E731
    offset, scale = f(0.0), f(1.0) - f(0.0)
    if any(abs(f(v) - (offset + scale * v)) > 1e-9 * (1 + abs(v * scale)) for v in (2.0, -1.7, 0.31)):
        raise ValueError(f"{gate} angle {p} is not linear in {sym.name}")
    return Param(sym.name, scale, offset)
