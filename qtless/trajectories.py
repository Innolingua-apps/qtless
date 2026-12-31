"""Noisy simulation by Monte Carlo trajectories on the state vector.

Noise follows every gate, on each qubit the gate touched, depolarizing first, then damping:
  depolarizing p       with probability p apply X, Y or Z (p/3 each), as in PauliPropagator
  amplitude damping g  Kraus K0 = diag(1, sqrt(1-g)), K1 = sqrt(g) |0><1|: the jump happens
                       with probability g * P(qubit = 1), then the state is renormalised
  readout error r      each measured bit flips with probability r. Exact for expectations
                       (a Pauli term of weight w scales by (1-2r)^w); applied to samples.
Each trajectory is a pure state that unravels the channel, so the mean of its exact
expectation values is unbiased for the noisy expectation; the error reported is the
standard error of that mean.
"""
from __future__ import annotations

import numpy as np

from .circuit import Circuit
from .jobs import checkpoint
from .pauli import PauliSum
from .statevector import StateVector

_PAULIS = (np.array([[0, 1], [1, 0]]), np.array([[0, -1j], [1j, 0]]), np.diag([1.0, -1.0]))
_LOWER = np.array([[0, 1], [0, 0]])  # |0><1|, the damping jump up to sqrt(g)


def run(circuit: Circuit, obs: PauliSum | None, shots: int | None, device, *, depolarizing: float = 0.0,
        amplitude_damping: float = 0.0, readout_error: float = 0.0, trajectories: int = 200,
        seed: int | None = None, dtype=np.complex64):
    """Returns (expectation, standard error, counts); expectation and error are None without obs."""
    if trajectories < 1:
        raise ValueError("trajectories must be at least 1")
    rng = np.random.default_rng(seed)
    n = circuit.num_qubits
    sv = StateVector(n, device, dtype=dtype)
    xp = sv.xp
    stochastic = depolarizing > 0 or amplitude_damping > 0
    runs = trajectories if stochastic else 1
    damp_keep = np.diag([1.0, np.sqrt(1.0 - amplitude_damping)])
    values, counts = [], {}
    per_run = -(-shots // runs) if shots else 0
    left = shots or 0
    total = runs * len(circuit.ops)
    for t in range(runs):
        sv.reset()
        for j, op in enumerate(circuit.ops):
            checkpoint(t * len(circuit.ops) + j, total)
            sv.apply_matrix(op.matrix(), op.qubits)
            for q in op.qubits:
                if depolarizing and rng.random() < depolarizing:
                    sv.apply_matrix(_PAULIS[rng.integers(3)], (q,))
                if amplitude_damping:
                    p1 = float(sv.marginal([q])[1])
                    if rng.random() < amplitude_damping * p1:
                        sv.apply_matrix(_LOWER, (q,))
                        norm = np.sqrt(p1)
                    else:
                        sv.apply_matrix(damp_keep, (q,))
                        norm = np.sqrt(1.0 - amplitude_damping * p1)
                    sv.psi = sv.psi * xp.asarray(1.0 / norm, dtype=sv.psi.real.dtype)
        if obs is not None:
            values.append(sv.expectation(_readout_scaled(obs, readout_error)))
        if left > 0:
            k = min(per_run, left)
            left -= k
            for bits, c in sv.sample(k, int(rng.integers(2**63))).items():
                counts[bits] = counts.get(bits, 0) + c
    if counts and readout_error:
        counts = _flip(counts, readout_error, rng)
    if obs is None:
        return None, None, counts or None
    vals = np.asarray(values, dtype=float)
    se = float(vals.std(ddof=1) / np.sqrt(len(vals))) if len(vals) > 1 else 0.0
    return float(vals.mean()), se, counts or None


def _readout_scaled(obs: PauliSum, r: float) -> PauliSum:
    if not r:
        return obs
    return PauliSum([(c * (1 - 2 * r) ** len(ps), ps) for c, ps in obs.terms])


def _flip(counts: dict[str, int], r: float, rng) -> dict[str, int]:
    out: dict[str, int] = {}
    for bits, c in counts.items():
        b = np.frombuffer(bits.encode(), dtype=np.uint8) - ord("0")
        flips = rng.random((c, len(bits))) < r
        rows = (b[None, :] ^ flips).astype(np.uint8) + ord("0")
        keys, cnt = np.unique(rows, axis=0, return_counts=True)
        for k, m in zip(keys, cnt):
            s = k.tobytes().decode()
            out[s] = out.get(s, 0) + int(m)
    return out
