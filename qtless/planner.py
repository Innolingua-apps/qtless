"""Automatic method selection.

The user describes *what* they want (expectation values, samples) and qtless
picks *how*: the cheapest method that is exact on this device, falling back to
a controlled approximation with an error estimate, and says why.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .circuit import Circuit, decompose_to_2q, lightcone
from .device import Device, get_device
from .gates import operator_schmidt_rank
from .pauli import PauliSum
from .stabilizer import is_clifford
from .statevector import default_engine

# Tensor networks are chosen when the path finder's FLOP count, at the measured cuTensorNet
# rate on the GB10, means at most TN_MAX_SECONDS of contraction.
TN_FLOPS_PER_SECOND = {np.dtype(np.complex64): 3e11, np.dtype(np.complex128): 3e10}
TN_MAX_SECONDS = 60.0
# Cones wider than this are not even costed: path search alone took 15 s on an 80-qubit cone
# that needed 1e21 FLOPs, and every measured cone above 46 qubits was far out of reach.
TN_MAX_CONE = 48


@dataclass
class Plan:
    method: str  # stabilizer | statevector | lightcone | mps | tensornet | pauliprop | trajectories
    exact: bool
    reason: str
    memory_bytes: int
    device: str
    details: dict = field(default_factory=dict)
    alternatives: list[str] = field(default_factory=list)
    budget: str = ""  # device memory budget and where it came from

    def explain(self) -> str:
        lines = [
            f"method      : {self.method} ({'exact' if self.exact else 'approximate, with error estimate'})",
            f"device      : {self.device}",
            f"memory      : {fmt_bytes(self.memory_bytes)}",
            *([f"budget      : {self.budget}"] if self.budget else []),
            f"why         : {self.reason}",
        ]
        for k, v in self.details.items():
            lines.append(f"{k:<12}: {v}")
        for a in self.alternatives:
            lines.append(f"not chosen  : {a}")
        return "\n".join(lines)


def fmt_bytes(b: float) -> str:
    if b >= 1024**7:
        return f"2^{math.log2(b):.0f} B"
    b = float(b)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} EB"


def bond_bound_log2(circ: Circuit) -> list[float]:
    """Upper bound (log2) on the MPS bond dimension at every cut, from gate operator-Schmidt ranks."""
    n = circ.num_qubits
    logs = np.zeros(max(n - 1, 0))
    rank_cache: dict = {}
    for op in decompose_to_2q(circ).ops:
        if len(op.qubits) != 2:
            continue
        key = (op.name, op.params)
        if key not in rank_cache:
            rank_cache[key] = 4 if op.is_symbolic else operator_schmidt_rank(op.matrix())
        lo, hi = sorted(op.qubits)
        logs[lo:hi] += math.log2(rank_cache[key])
    cap = np.array([min(c + 1, n - c - 1) for c in range(n - 1)], dtype=float)
    return list(np.minimum(logs, cap))


# truncated-MPS time on the GPU (bench/mps_cost.py): seconds ~ a * updates + b * sum (2 chi)^1.5.
# At these sizes the SVDs are launch- and memory-bound, so their cost grows far slower than chi^3;
# this fit is within 0.6-1.9x of measured on heavy-hex, line, grid and random circuits.
MPS_SECONDS_PER_UPDATE = 5.3e-4
MPS_SECONDS_PER_WORK = 2.2e-5


def mps_work(circ: Circuit, max_bond: int) -> tuple[int, float]:
    """(adjacent two-site updates, sum of (2 chi)^1.5 over them) for a truncated MPS run.
    A gate on qubits lo < hi is routed with swaps, so it costs 2 (hi - lo) - 1 updates (cuts
    lo..hi-2 are crossed twice, cut hi-1 once); chi at a cut grows with the operator-Schmidt
    ranks of the gates across it (as in bond_bound_log2) and is capped by max_bond and the
    cut's size."""
    n = circ.num_qubits
    logs = np.zeros(max(n - 1, 0))
    cap = np.array([min(c + 1, n - c - 1) for c in range(n - 1)], dtype=float)
    cap = np.minimum(cap, math.log2(max(max_bond, 1)))
    rank_cache: dict = {}
    steps, work = 0, 0.0
    for op in decompose_to_2q(circ).ops:
        if len(op.qubits) != 2:
            continue
        key = (op.name, op.params)
        if key not in rank_cache:
            rank_cache[key] = 4 if op.is_symbolic else operator_schmidt_rank(op.matrix())
        lo, hi = sorted(op.qubits)
        logs[lo:hi] = np.minimum(logs[lo:hi] + math.log2(rank_cache[key]), cap[lo:hi])
        cost = (2.0 ** (logs[lo:hi] + 1)) ** 1.5
        steps += 2 * (hi - lo) - 1
        work += 2 * float(np.sum(cost)) - float(cost[-1])
    return steps, work


def mps_seconds(circ: Circuit, max_bond: int) -> float:
    """Estimated GPU seconds for a truncated MPS run at max_bond (CPU runs are slower)."""
    steps, work = mps_work(circ, max_bond)
    return MPS_SECONDS_PER_UPDATE * steps + MPS_SECONDS_PER_WORK * work


def budget_text(dev: Device) -> str:
    """How much memory the plan was budgeted against, and why that much."""
    b = fmt_bytes(dev.memory_bytes)
    if dev.budget_source == "profile":
        text = f"{b} (hypothetical: {dev.name.removesuffix(' (budget)')} profile)"
        if dev.live_bytes is not None and dev.memory_bytes > dev.live_bytes:
            text += (f"; exceeds the {fmt_bytes(dev.live_bytes)} live budget on this machine, "
                     "so a plan that needs more will not run here")
        return text
    if dev.reserve_bytes:
        return (f"{b} ({fmt_bytes(dev.available_bytes)} available from {dev.budget_source}, "
                f"{fmt_bytes(dev.reserve_bytes)} reserved for other processes)")
    return f"{b} (from {dev.budget_source})" if dev.budget_source else b


def make_plan(circ: Circuit, observables: PauliSum | None = None, shots: int | None = None,
              device: str | Device | None = None, max_bond: int = 1024, dtype=np.complex64) -> Plan:
    dev = get_device(device)
    plan = _choose(circ, observables, shots, dev, max_bond, dtype)
    plan.budget = budget_text(dev)
    return plan


def _choose(circ: Circuit, observables: PauliSum | None, shots: int | None, dev: Device,
            max_bond: int, dtype) -> Plan:
    n = circ.num_qubits
    item = np.dtype(dtype).itemsize
    sv_max = dev.max_statevector_qubits(dtype)
    sv_mem = (2**n) * item
    alts: list[str] = []
    symbolic = bool(circ.parameters)

    if not symbolic and is_clifford(circ):
        return Plan("stabilizer", True, "every gate is Clifford, so the state is a stabilizer state (polynomial cost)",
                    2 * (2 * n) * n, dev.name,
                    alternatives=[f"statevector: needs {fmt_bytes(sv_mem)}"] if n > 20 else [])

    if n <= sv_max:
        return Plan("statevector", True, f"{n} qubits fit in device memory (limit {sv_max} at {np.dtype(dtype).name})",
                    sv_mem, dev.name, {"engine": f"{default_engine(dev, n, dtype)}, fused gates"})
    alts.append(f"statevector: needs {fmt_bytes(sv_mem)}, device has {fmt_bytes(dev.memory_bytes)} (limit {sv_max} qubits)")

    bounds = bond_bound_log2(circ)
    max_chi_log = max(bounds, default=0.0)
    if observables is not None and shots is None:
        widths = []
        for _c, ps in observables.terms:
            if ps:
                sub, _ = lightcone(circ, ps)
                widths.append(sub.num_qubits)
        w = max(widths, default=0)
        if w <= sv_max:
            return Plan("lightcone", True,
                        f"each observable term only depends on <= {w} qubits (its backward light cone), "
                        f"small enough for exact state-vector simulation",
                        (2**w) * item, dev.name, {"widest cone": w, "terms": len(widths)}, alts)
        alts.append(f"lightcone: widest cone has {w} qubits (> {sv_max})")

    if max_chi_log <= math.log2(max_bond):
        chi = [2 ** b for b in bounds]
        mem = int(sum(c * c * 2 * 16 for c in chi))
        return Plan("mps", True, f"entanglement across every cut is provably <= 2^{max_chi_log:.0f} "
                    f"bond dimension (<= max_bond {max_bond}), so MPS is exact",
                    mem, dev.name, {"max bond bound": int(2**max_chi_log)}, alts)
    alts.append(f"exact MPS: bond-dimension bound 2^{max_chi_log:.0f} > max_bond {max_bond}")

    if observables is not None and shots is None and not symbolic and dev.is_gpu:
        from . import tensornet

        if tensornet.usable() and w > TN_MAX_CONE:
            alts.append(f"tensornet: widest cone has {w} qubits (> {TN_MAX_CONE}, beyond reach)")
        elif tensornet.usable():
            limit = int(dev.memory_bytes * 0.8)
            rate = TN_FLOPS_PER_SECOND.get(np.dtype(dtype), 3e11)
            cost = tensornet.cost(circ, observables, dtype, memory_limit=limit,
                                  stop_above=TN_MAX_SECONDS * rate)
            secs = cost["flops"] / rate
            if secs <= TN_MAX_SECONDS:
                return Plan("tensornet", True,
                            f"light cones too wide for a state vector, but contracting them as a tensor network "
                            f"takes about {secs:.2g}s ({cost['flops']:.2g} FLOPs), exact up to rounding",
                            limit, dev.name, {"flops": f"{cost['flops']:.3g}", "slices": cost["slices"],
                                              "memory_limit": limit}, alts)
            if "error" in cost:
                alts.append(f"tensornet: no contraction path found within {fmt_bytes(limit)} ({cost['error']})")
            else:
                alts.append(f"tensornet: about {secs:.0f}s ({cost['flops']:.2g} FLOPs) > {TN_MAX_SECONDS:.0f}s budget")
    if observables is not None and shots is None and not symbolic:
        return Plan("pauliprop", False, "wide, entangled circuit and only expectation values requested: "
                    "Pauli propagation with coefficient truncation, error bound reported",
                    0, "cpu", {}, alts + [f"approximate MPS at bond {max_bond}: about "
                                          f"{_secs_text(mps_seconds(circ, max_bond))} on a GPU"])
    chi_mem = int((n - 1) * max_bond * max_bond * 2 * 16)
    secs = mps_seconds(circ, max_bond)
    return Plan("mps", False, f"sampling/amplitudes on a wide entangled circuit: truncated MPS at bond {max_bond}, "
                f"discarded weight reported as a fidelity estimate; about {_secs_text(secs)} on a GPU",
                chi_mem, dev.name, {"max_bond": max_bond, "estimated_seconds_gpu": round(secs, 1)}, alts)


def _secs_text(secs: float) -> str:
    return f"{secs:.0f}s" if secs < 120 else f"{secs / 60:.0f} min"
