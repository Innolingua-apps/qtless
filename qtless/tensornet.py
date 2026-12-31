"""Tensor-network contraction with cuTensorNet.

A circuit becomes one tensor per gate: (2,)*2k with modes (outputs..., inputs...), on |0>
vectors per qubit. For an amplitude the network is closed with <b_q| on every qubit. For
<psi|P|psi> the light cone of P (circuit.lightcone, commutation-aware) is taken first, the
ket network is joined to its complex conjugate through P on the observable's qubits and
directly elsewhere. cuTensorNet finds the contraction path; this module only builds the
network. Exact up to floating-point rounding. cuquantum is imported when first used.

`memory_limit` (bytes) makes cuTensorNet slice the contraction so that its workspace fits; `cost()`
asks the path finder, without contracting, what a run would take.
"""
from __future__ import annotations

import functools
import itertools

import numpy as np

from .circuit import Circuit, lightcone
from .pauli import PauliSum

_P = {"X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]), "Z": np.diag([1, -1])}


@functools.cache
def usable() -> bool:
    """cuTensorNet is importable and a CUDA GPU is present."""
    try:
        import cupy
        from cuquantum import tensornet  # noqa: F401

        return cupy.cuda.runtime.getDeviceCount() > 0 and not cupy.cuda.runtime.is_hip
    except Exception:  # noqa: BLE001 - any failure means "not usable here"
        return False


def _operands(args, dtype):
    import cupy as cp

    return [cp.asarray(a, dtype=dtype) if isinstance(a, np.ndarray) else a for a in args]


# the path search samples randomly; a fixed seed makes planning (and so the method chosen)
# repeatable: unseeded, a tight memory limit found a path in some runs and not in others
PATH_SEARCH = {"seed": 1}


def _options(memory_limit):
    return {"memory_limit": int(memory_limit)} if memory_limit else None


def _contract(args, dtype, memory_limit=None):
    from cuquantum import tensornet

    return complex(tensornet.contract(*_operands(args, dtype), options=_options(memory_limit)).get())


def _layer(circ: Circuit, modes: list[int], counter, conj: bool) -> list:
    """Operands for the gates of circ, advancing modes[q] (the open index of qubit q)."""
    args = []
    for op in circ.ops:
        if op.is_symbolic:
            raise ValueError("bind parameters before tensor-network contraction")
        k = len(op.qubits)
        U = op.matrix()
        U = (np.conj(U) if conj else U).reshape((2,) * (2 * k))
        out = [next(counter) for _ in range(k)]
        args += [U, out + [modes[q] for q in op.qubits]]
        for q, m in zip(op.qubits, out):
            modes[q] = m
    return args


def _start(n: int, counter) -> tuple[list, list[int]]:
    modes = [next(counter) for _ in range(n)]
    args = []
    for m in modes:
        args += [np.array([1.0, 0.0]), [m]]
    return args, modes


def amplitude(circ: Circuit, bitstring: str, dtype=np.complex128, memory_limit: int | None = None) -> complex:
    """<bitstring|U|0...0>; qubit 0 is the first character, as in StateVector.amplitude."""
    n = circ.num_qubits
    if len(bitstring) != n or set(bitstring) - {"0", "1"}:
        raise ValueError(f"bitstring must be {n} characters of 0/1, got {bitstring!r}")
    counter = itertools.count()
    args, modes = _start(n, counter)
    args += _layer(circ, modes, counter, conj=False)
    for q, b in enumerate(bitstring):
        args += [np.eye(2)[int(b)], [modes[q]]]
    return _contract(args + [[]], dtype, memory_limit)


def _term_network(circ: Circuit, ps: dict[int, str]) -> list:
    sub, order = lightcone(circ, ps)
    local = {order.index(q): p for q, p in ps.items()}
    n = sub.num_qubits
    counter = itertools.count()
    ket, kmodes = _start(n, counter)
    ket += _layer(sub, kmodes, counter, conj=False)
    bra, bmodes = _start(n, counter)
    bra += _layer(sub, bmodes, counter, conj=True)
    join = []
    for q in range(n):
        P = _P[local[q]] if q in local else np.eye(2)
        join += [P, [bmodes[q], kmodes[q]]]
    return ket + bra + join + [[]]


def cost(circ: Circuit, obs, dtype=np.complex64, memory_limit: int | None = None,
         stop_above: float | None = None) -> dict:
    """What expectation() would take, from cuTensorNet's path finder: total FLOPs, the
    largest intermediate (elements) and the most slices of any term. With `stop_above`, the
    remaining terms are not costed once the FLOP total passes it."""
    from cuquantum import tensornet

    total = {"flops": 0.0, "largest_intermediate": 0, "slices": 1}
    for _c, ps in PauliSum.parse(obs).terms:
        if not ps:
            continue
        try:
            _, info = tensornet.contract_path(*_operands(_term_network(circ, ps), dtype),
                                              options=_options(memory_limit), optimize=PATH_SEARCH)
        except Exception as e:  # noqa: BLE001 - e.g. no path fits the memory limit
            return {"flops": float("inf"), "largest_intermediate": 0, "slices": 0,
                    "error": f"{type(e).__name__}: {e}"}
        total["flops"] += float(info.opt_cost)
        total["largest_intermediate"] = max(total["largest_intermediate"], int(info.largest_intermediate))
        total["slices"] = max(total["slices"], int(info.num_slices))
        if stop_above is not None and total["flops"] > stop_above:
            break
    return total


def expectation(circ: Circuit, obs, dtype=np.complex128, memory_limit: int | None = None) -> float:
    """<0|U^dag O U|0> for a Pauli sum O, one contraction per term."""
    obs = PauliSum.parse(obs)
    for op in circ.ops:
        if op.is_symbolic:
            raise ValueError("bind parameters before tensor-network contraction")
    from .jobs import checkpoint

    total = 0.0
    for k, (c, ps) in enumerate(obs.terms):
        checkpoint(k, len(obs.terms))
        if ps:
            total += float(np.real(c)) * _contract(_term_network(circ, ps), dtype, memory_limit).real
        else:
            total += float(np.real(c))
    return total
