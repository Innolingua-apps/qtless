"""Pauli propagation: Heisenberg-picture expectation values for wide circuits.

The observable O is written as a sum of Pauli strings and pushed backwards
through the circuit, O -> G^dag O G. Clifford gates permute strings (no
growth); a non-Clifford rotation splits each string it anticommutes with into
two. Strings with |coeff| below `min_coeff` are dropped; the sum of dropped
|coeff| is a rigorous bound on the absolute error of <O> (each string has
|<P>| <= 1 and the remaining evolution is contractive), so every number comes
with an error bar. That bound is very loose; the L2 norm of the dropped
coefficients is a typical-error estimate (not guaranteed; it covered every case
in docs/pauliprop_error_estimates.md). Depolarizing noise is nearly free here: it just damps
coefficients, which also keeps the string count small.

Strings are bit-packed into uint64 words, so 127- or 1000-qubit circuits cost
the same per string as 64-qubit ones. The arrays live on the device's array module (NumPy
or CuPy); merging equal strings is a lexsort, a boundary mask and a segment sum, the
same on both.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np

from .circuit import Circuit, Op, decompose_to_2q
from .device import get_device
from .gates import pauli_transfer
from .jobs import checkpoint
from .pauli import PauliSum


@cache
def _heisenberg_rules(name: str, params: tuple):
    from .gates import GATES

    k = GATES[name].num_qubits
    U = Op(name, tuple(range(k)), params).matrix()
    R = pauli_transfer(U, heisenberg=True)
    main_out = np.empty(R.shape[0], dtype=np.int64)
    main_val = np.empty(R.shape[0])
    extras = []  # (in_index, out_index, value)
    for a in range(R.shape[0]):
        nz = np.flatnonzero(R[a])
        main_out[a], main_val[a] = nz[0], R[a, nz[0]]
        for b in nz[1:]:
            extras.append((a, int(b), float(R[a, b])))
    return main_out, main_val, extras


@cache
def _expansion_table(name: str, params: tuple):
    """Per input label a: count[a] outputs, out[a, k] and val[a, k] for k < count[a]."""
    main_out, main_val, extras = _heisenberg_rules(name, params)
    m = len(main_out)
    rows = [[(int(main_out[a]), float(main_val[a]))] for a in range(m)]
    for a, b, v in extras:
        rows[a].append((b, v))
    k = max(len(r) for r in rows)
    out = np.zeros((m, k), dtype=np.int64)
    val = np.zeros((m, k))
    for a, r in enumerate(rows):
        for j, (b, v) in enumerate(r):
            out[a, j], val[a, j] = b, v
    return np.array([len(r) for r in rows]), out, val


@dataclass
class PauliPropResult:
    value: float
    error_bound: float
    max_terms: int
    final_terms: int
    error_estimate: float = 0.0  # sqrt(sum c^2) over dropped coefficients: typical, not rigorous
    capped: int = 0  # truncations where max_terms dropped strings above min_coeff (counted in the bound)


class PauliPropagator:
    def __init__(self, num_qubits: int, min_coeff: float = 1e-5, max_weight: int | None = None,
                 max_terms: int = 5_000_000, depolarizing: float = 0.0, on_drop=None, device="cpu",
                 gpu_from: int | None = None):
        self.n = num_qubits
        self.device = get_device(device)
        self.xp = self.device.xp
        # On a GPU device, gpu_from=k starts on the CPU and moves the strings to the GPU once
        # there are k of them: below that, kernel launches cost more than the work.
        self.gpu_from = gpu_from if self.device.is_gpu else None
        self.ran_on = "cpu"
        self.W = (num_qubits + 63) // 64
        self.min_coeff = min_coeff
        self.max_weight = max_weight
        self.max_terms = max_terms
        self.depolarizing = depolarizing
        # on_drop(step, X, Z, c): the strings a truncation drops (host arrays), `step` forward gates in.
        # Truncation is linear, so the error of <O> is exactly sum c_i <P_i> on those states.
        self.on_drop = on_drop
        self._step = 0
        self._dropped_sq = 0.0
        self._capped = 0

    # -- packing ---------------------------------------------------------------------
    def _pack(self, obs: PauliSum):
        x, z, c = obs.xz_bits(self.n)
        X = np.zeros((len(c), self.W), dtype=np.uint64)
        Z = np.zeros((len(c), self.W), dtype=np.uint64)
        for q in range(self.n):
            w, b = q >> 6, np.uint64(q & 63)
            X[:, w] |= x[:, q].astype(np.uint64) << b
            Z[:, w] |= z[:, q].astype(np.uint64) << b
        xp = self.xp
        return xp.asarray(X), xp.asarray(Z), xp.asarray(c.astype(np.float64))

    @staticmethod
    def _get(A, q):
        return ((A[:, q >> 6] >> np.uint64(q & 63)) & np.uint64(1)).astype(np.int64)

    @staticmethod
    def _set(A, q, bits):
        w, b = q >> 6, np.uint64(q & 63)
        A[:, w] = (A[:, w] & ~(np.uint64(1) << b)) | (bits.astype(np.uint64) << b)

    # -- core ---------------------------------------------------------------------------
    def _apply(self, op: Op, X, Z, c):
        xp = self.xp
        count, out_t, val_t = _expansion_table(op.name, tuple(float(p) for p in op.params))
        qs = op.qubits
        idx = xp.zeros(len(c), dtype=np.int64)
        for j, q in enumerate(qs):
            idx |= (self._get(X, q) | (self._get(Z, q) << 1)) << (2 * j)
        grew = out_t.shape[1] > 1
        if grew:
            cnt = xp.asarray(count)[idx]
            starts = xp.cumsum(cnt) - cnt
            total = int(starts[-1] + cnt[-1]) if len(c) else 0
            grew = total > len(c)
        if grew:
            # string i becomes cnt[i] rows; row r is output k = r - starts[i] of string i
            src = xp.repeat(xp.arange(len(c)), cnt)
            k = xp.arange(total) - starts[src]
            idx, X, Z, c = idx[src], X[src], Z[src], c[src]
            out = xp.asarray(out_t)[idx, k]
            c = c * xp.asarray(val_t)[idx, k]
        else:
            out = xp.asarray(out_t[:, 0])[idx]
            c = c * xp.asarray(val_t[:, 0])[idx]
        for j, q in enumerate(qs):
            lab = (out >> (2 * j)) & 3
            self._set(X, q, lab & 1)
            self._set(Z, q, lab >> 1)
        return X, Z, c, grew

    def _noise(self, op: Op, X, Z, c):
        f = 1.0 - 4.0 * self.depolarizing / 3.0
        for q in op.qubits:
            nontriv = (self._get(X, q) | self._get(Z, q)).astype(bool)
            c = self.xp.where(nontriv, c * f, c)
        return c

    def _merge(self, X, Z, c):
        xp = self.xp
        key = xp.concatenate([X, Z], axis=1)
        order = xp.lexsort(key.T)
        ks = key[order]
        start = xp.ones(len(c), dtype=bool)
        start[1:] = xp.any(ks[1:] != ks[:-1], axis=1)
        group = xp.cumsum(start) - 1
        first = order[start]
        c = xp.bincount(group, weights=c[order], minlength=len(first))
        return X[first], Z[first], c

    def _truncate(self, X, Z, c):
        xp, host = self.xp, self.device.to_host
        dropped = 0.0
        keep = xp.abs(c) >= self.min_coeff
        if self.max_weight is not None:
            wt = xp.bitwise_count(X | Z).sum(axis=1)
            keep &= wt <= self.max_weight
        if not bool(keep.all()):
            dropped += float(xp.abs(c[~keep]).sum())
            self._dropped_sq += float((c[~keep] ** 2).sum())
            if self.on_drop:
                self.on_drop(self._step, host(X[~keep]), host(Z[~keep]), host(c[~keep]))
            X, Z, c = X[keep], Z[keep], c[keep]
        if len(c) > self.max_terms:
            self._capped += 1
            order = xp.argsort(-xp.abs(c))
            dropped += float(xp.abs(c[order[self.max_terms:]]).sum())
            self._dropped_sq += float((c[order[self.max_terms:]] ** 2).sum())
            if self.on_drop:
                rest = order[self.max_terms:]
                self.on_drop(self._step, host(X[rest]), host(Z[rest]), host(c[rest]))
            sel = order[: self.max_terms]
            X, Z, c = X[sel], Z[sel], c[sel]
        return X, Z, c, dropped

    def expectation(self, circ: Circuit, obs) -> PauliPropResult:
        obs = PauliSum.parse(obs)
        circ = decompose_to_2q(circ)
        if self.gpu_from:
            self.xp = np
        X, Z, c = self._pack(obs)
        bound, peak = 0.0, len(c)
        self._dropped_sq, self._capped = 0.0, 0
        for i in range(len(circ.ops) - 1, -1, -1):
            checkpoint(len(circ.ops) - 1 - i, len(circ.ops))
            op = circ.ops[i]
            self._step = i  # gates still to apply (forward order): circ.ops[:i]
            if op.is_symbolic:
                raise ValueError("bind parameters before Pauli propagation")
            if self.depolarizing:
                c = self._noise(op, X, Z, c)
            X, Z, c, grew = self._apply(op, X, Z, c)
            if grew or self.depolarizing:
                if grew:
                    X, Z, c = self._merge(X, Z, c)
                X, Z, c, d = self._truncate(X, Z, c)
                bound += d
                if self.xp is np and self.gpu_from and len(c) >= self.gpu_from:
                    self.xp = self.device.xp
                    X, Z, c = self.xp.asarray(X), self.xp.asarray(Z), self.xp.asarray(c)
            peak = max(peak, len(c))
        self.ran_on = "gpu" if self.xp is not np else "cpu"
        diag = ~self.xp.any(X, axis=1)  # only I/Z strings survive on |0...0>
        return PauliPropResult(float(c[diag].sum()), bound, peak, len(c), float(np.sqrt(self._dropped_sq)),
                               self._capped)
