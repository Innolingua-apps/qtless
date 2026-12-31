"""Stabilizer (Clifford) engine: Aaronson-Gottesman tableau, vectorized.

Any 1- or 2-qubit gate whose matrix is Clifford is accepted (detected
numerically), so rz(pi/2), sx, iswap and friends work, not just H/S/CX.
Cost per gate is O(n); per measurement O(n^2). Thousands of qubits are fine.
"""
from __future__ import annotations

from functools import cache

import numpy as np

from .circuit import Circuit, Op
from .gates import clifford_table
from .pauli import PauliSum


@cache
def _table_for(name: str, params: tuple):
    U = Op(name, tuple(range(_nq(name))), params).matrix()
    return clifford_table(U, heisenberg=False)


def _nq(name: str) -> int:
    from .gates import GATES

    return GATES[name].num_qubits


def is_clifford_op(op: Op) -> bool:
    if op.is_symbolic or op.gate.num_qubits > 2:
        return False
    return _table_for(op.name, tuple(float(p) for p in op.params)) is not None


def is_clifford(circ: Circuit) -> bool:
    return all(is_clifford_op(op) for op in circ.ops)


def _g(x1, z1, x2, z2):
    """Exponent of i picked up when multiplying Pauli (x1,z1) by (x2,z2) (AG g-function)."""
    x1 = x1.astype(np.int8); z1 = z1.astype(np.int8); x2 = x2.astype(np.int8); z2 = z2.astype(np.int8)
    return np.where(
        (x1 == 1) & (z1 == 1), z2 - x2,
        np.where(x1 == 1, z2 * (2 * x2 - 1), np.where(z1 == 1, x2 * (1 - 2 * z2), 0)),
    )


class Stabilizer:
    def __init__(self, num_qubits: int, seed: int | None = None):
        self.n = n = num_qubits
        self.rng = np.random.default_rng(seed)
        # rows 0..n-1 destabilizers, n..2n-1 stabilizers
        self.x = np.zeros((2 * n, n), dtype=np.uint8)
        self.z = np.zeros((2 * n, n), dtype=np.uint8)
        self.r = np.zeros(2 * n, dtype=np.uint8)
        idx = np.arange(n)
        self.x[idx, idx] = 1
        self.z[n + idx, idx] = 1

    def copy(self) -> Stabilizer:
        s = Stabilizer.__new__(Stabilizer)
        s.n, s.rng = self.n, self.rng
        s.x, s.z, s.r = self.x.copy(), self.z.copy(), self.r.copy()
        return s

    # -- gates -------------------------------------------------------------------
    def apply(self, op: Op):
        tab = _table_for(op.name, tuple(float(p) for p in op.params)) if not op.is_symbolic else None
        if tab is None:
            raise ValueError(f"{op.name}{op.params} is not a Clifford gate")
        out, sign = tab
        qs = op.qubits
        idx = np.zeros(2 * self.n, dtype=np.int64)
        for j, q in enumerate(qs):
            idx |= (self.x[:, q].astype(np.int64) | (self.z[:, q].astype(np.int64) << 1)) << (2 * j)
        new = out[idx]
        self.r ^= (sign[idx] < 0).astype(np.uint8)
        for j, q in enumerate(qs):
            lab = (new >> (2 * j)) & 3
            self.x[:, q] = lab & 1
            self.z[:, q] = lab >> 1
        return self

    def run(self, circ: Circuit):
        for op in circ.ops:
            self.apply(op)
        return self

    # -- row algebra ---------------------------------------------------------------
    def _rowmult(self, hx, hz, hr, ix, iz, ir):
        """Multiply Pauli rows i into rows h (vectorized over leading axis). Returns new (x, z, r)."""
        phase = (2 * hr.astype(np.int64) + 2 * ir.astype(np.int64) + _g(ix, iz, hx, hz).sum(axis=-1)) % 4
        return hx ^ ix, hz ^ iz, (phase == 2).astype(np.uint8)

    # -- measurement -------------------------------------------------------------------
    def measure(self, q: int) -> int:
        n = self.n
        stab_hits = np.flatnonzero(self.x[n:, q]) + n
        if len(stab_hits):
            p = stab_hits[0]
            rows = np.flatnonzero(self.x[:, q])
            rows = rows[rows != p]
            if len(rows):
                nx, nz, nr = self._rowmult(self.x[rows], self.z[rows], self.r[rows],
                                           self.x[p][None], self.z[p][None], self.r[p][None])
                self.x[rows], self.z[rows], self.r[rows] = nx, nz, nr
            self.x[p - n], self.z[p - n], self.r[p - n] = self.x[p], self.z[p], self.r[p]
            self.x[p] = 0
            self.z[p] = 0
            self.z[p, q] = 1
            outcome = int(self.rng.integers(2))
            self.r[p] = outcome
            return outcome
        sx, sz, sr = self._product(np.flatnonzero(self.x[:n, q]) + n)
        return int(sr)

    def _product(self, rows):
        """Ordered product of tableau rows, vectorized with prefix XORs.

        The phase of row_k * (row_0 ... row_{k-1}) only depends on row_k and the
        prefix product's bits, so all phase increments come from one pass.
        """
        n = self.n
        if len(rows) == 0:
            return np.zeros(n, np.uint8), np.zeros(n, np.uint8), np.uint8(0)
        X, Z, R = self.x[rows], self.z[rows], self.r[rows]
        PX = np.bitwise_xor.accumulate(X, axis=0)
        PZ = np.bitwise_xor.accumulate(Z, axis=0)
        prevX = np.vstack([np.zeros((1, n), np.uint8), PX[:-1]])
        prevZ = np.vstack([np.zeros((1, n), np.uint8), PZ[:-1]])
        phase = (2 * int(R.astype(np.int64).sum()) + int(_g(X, Z, prevX, prevZ).sum())) % 4
        return PX[-1], PZ[-1], np.uint8(phase == 2)

    def sample(self, shots: int) -> dict[str, int]:
        """Z-basis samples without collapsing the state.

        Outcomes are uniform over the affine space cut out by the Z-type part of
        the stabilizer group, so one GF(2) elimination serves every shot.
        """
        n = self.n
        # 1. row-reduce the stabilizers' X block; rows left with no X are Z-type
        M = np.concatenate([self.x[n:], self.z[n:]], axis=1).astype(bool)
        row = 0
        for q in range(n):
            hits = np.flatnonzero(M[row:, q]) + row
            if len(hits) == 0:
                continue
            p = hits[0]
            M[[row, p]] = M[[p, row]]
            others = np.flatnonzero(M[:, q])
            others = others[others != row]
            M[others] ^= M[row]
            row += 1
        A = M[row:, n:]  # Z-type stabilizers: parity(bits & a) = sign bit
        rhs = np.array([self._sign_of_z(a) for a in A], dtype=bool)
        # 2. solve A b = rhs over GF(2): particular solution + null-space basis
        A = A.copy()
        pivots = []
        r = 0
        for q in range(n):
            hits = np.flatnonzero(A[r:, q]) + r if r < len(A) else []
            if len(hits) == 0:
                continue
            p = hits[0]
            A[[r, p]] = A[[p, r]]
            rhs[[r, p]] = rhs[[p, r]]
            others = np.flatnonzero(A[:, q])
            others = others[others != r]
            A[others] ^= A[r]
            rhs[others] ^= rhs[r]
            pivots.append(q)
            r += 1
        free = [q for q in range(n) if q not in set(pivots)]
        base = np.zeros(n, dtype=bool)
        base[pivots] = rhs[: len(pivots)]
        basis = np.zeros((len(free), n), dtype=bool)
        for i, f in enumerate(free):
            basis[i, f] = True
            basis[i, pivots] = A[: len(pivots), f]
        coins = self.rng.integers(0, 2, size=(shots, len(free))).astype(np.uint8)
        bits = (base[None, :].astype(np.uint8) + coins @ basis.astype(np.uint8)) % 2
        counts: dict[str, int] = {}
        for row_bits in bits:
            key = "".join(map(str, row_bits))
            counts[key] = counts.get(key, 0) + 1
        return counts

    def _sign_of_z(self, zbits) -> bool:
        """Sign bit s with (-1)^s Z^zbits in the stabilizer group."""
        n = self.n
        zbits = zbits.astype(np.uint8)
        anti_d = np.bitwise_xor.reduce(self.x[:n] & zbits, axis=1)
        _, _, sr = self._product(np.flatnonzero(anti_d) + n)
        return bool(sr)

    # -- expectation values -------------------------------------------------------------
    def expectation(self, obs) -> float:
        obs = PauliSum.parse(obs)
        total = 0.0
        px_all, pz_all, coeffs = obs.xz_bits(self.n)
        n = self.n
        for px, pz, c in zip(px_all, pz_all, coeffs):
            # anticommutes with some stabilizer -> 0
            anti = (self.x[n:] & pz) ^ (self.z[n:] & px)
            if np.any(np.bitwise_xor.reduce(anti, axis=1)):
                continue
            anti_d = np.bitwise_xor.reduce((self.x[:n] & pz) ^ (self.z[:n] & px), axis=1)
            sx, sz, sr = self._product(np.flatnonzero(anti_d) + n)
            assert np.array_equal(sx, px) and np.array_equal(sz, pz)
            total += c * (-1.0 if sr else 1.0)
        return total
