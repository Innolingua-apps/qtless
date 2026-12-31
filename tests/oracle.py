"""Qiskit Aer as an independent reference for qtless results.

Aer runs in one spawned worker process, never in the test process: in-process, Aer's GPU
or OpenMP state next to cupy/cuQuantum segfaulted the gpu pass now and then. The
worker gets plain (name, params, qubits) tuples, so it imports neither qtless nor cupy.
Import this module only from tests marked `oracle` (or code that has Aer).
"""
from __future__ import annotations

import multiprocessing
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from qtless import Circuit

_pool: ProcessPoolExecutor | None = None


def _qiskit(n: int, ops):
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(n)
    for name, params, qubits in ops:
        # qtless is big-endian, qiskit little-endian: reversing the qubit labels makes
        # the two statevector arrays use the same index order.
        qs = [n - 1 - q for q in qubits]
        if name == "u3":
            qc.u(*params, qs[0])
        else:
            getattr(qc, name)(*params, *qs)
    return qc


def _ops(c: Circuit):
    return [(op.name, tuple(op.params), tuple(op.qubits)) for op in c.ops]


def to_qiskit(c: Circuit):
    return _qiskit(c.num_qubits, _ops(c))


def _aer_run(n: int, ops, precision: str) -> np.ndarray:
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    sim = AerSimulator(method="statevector", precision=precision)
    qc = _qiskit(n, ops)
    qc.save_statevector()
    result = sim.run(transpile(qc, sim, optimization_level=0)).result()
    return np.asarray(result.get_statevector())


def aer_statevector(c: Circuit, precision: str = "double") -> np.ndarray:
    """The final state of `c` from Aer, indexed like a qtless state vector."""
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
    return _pool.submit(_aer_run, c.num_qubits, _ops(c), precision).result()
