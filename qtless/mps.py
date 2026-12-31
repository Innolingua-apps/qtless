"""Matrix-product-state engine with an orthogonality center (TEBD-style).

Exact while bond dimensions stay below max_bond; beyond that it truncates the
smallest Schmidt values and reports the discarded weight, so users always know
how approximate a result is. Memory is O(n * chi^2) instead of O(2^n).
"""
from __future__ import annotations

import numpy as np

from .circuit import Circuit, Op, decompose_to_2q
from .device import Device, get_device
from .jobs import checkpoint
from .pauli import PauliSum

_P1 = {
    "I": np.eye(2, dtype=complex),
    "X": np.array([[0, 1], [1, 0]], dtype=complex),
    "Y": np.array([[0, -1j], [1j, 0]], dtype=complex),
    "Z": np.array([[1, 0], [0, -1]], dtype=complex),
}
_SWAP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=complex)


class MPS:
    def __init__(self, num_qubits: int, max_bond: int = 256, cutoff: float = 1e-12,
                 device: str | Device | None = None, dtype=np.complex128):
        self.n = num_qubits
        self.max_bond = max_bond
        self.cutoff = cutoff
        self.device = get_device(device)
        self.xp = self.device.xp
        self.dtype = dtype
        xp = self.xp
        self.A = []
        for _ in range(num_qubits):
            t = xp.zeros((1, 2, 1), dtype=dtype)
            t[0, 0, 0] = 1
            self.A.append(t)
        self.center = 0
        self.discarded = 0.0  # sum of relative discarded weights; 1 - this is a typical (not safe) fidelity
        # Rigorous: a truncation keeping weight 1 - eps moves the normalised state by
        # sqrt(2 - 2 sqrt(1 - eps)); gates are unitary, so the distances add (triangle inequality).
        self.norm_error = 0.0
        # Tighter: the same truncation turns the state's ray by arcsin(sqrt(eps)). The
        # Fubini-Study angle arccos|<a|b>| is a metric that ignores global phase and that
        # unitaries preserve, so these angles add too, and |<exact|mps>|^2 >= cos^2(sum).
        self.angle_error = 0.0
        self.max_bond_seen = 1

    # -- canonical form ---------------------------------------------------------
    def _move_center(self, target: int):
        xp = self.xp
        while self.center < target:
            i = self.center
            a = self.A[i]
            l, d, r = a.shape
            q, rr = xp.linalg.qr(a.reshape(l * d, r))
            self.A[i] = q.reshape(l, d, -1)
            self.A[i + 1] = xp.tensordot(rr, self.A[i + 1], axes=(1, 0))
            self.center += 1
        while self.center > target:
            i = self.center
            a = self.A[i]
            l, d, r = a.shape
            q, rr = xp.linalg.qr(a.reshape(l, d * r).T)
            self.A[i] = q.T.reshape(-1, d, r)
            self.A[i - 1] = xp.tensordot(self.A[i - 1], rr.T, axes=(2, 0))
            self.center -= 1

    # -- gates -------------------------------------------------------------------------
    def apply_1q(self, U, q: int):
        U = self.xp.asarray(U, dtype=self.dtype)
        self.A[q] = self.xp.einsum("st,ltr->lsr", U, self.A[q])

    def apply_2q_adjacent(self, U, i: int):
        """U acts on (i, i+1) with i the more significant gate index."""
        xp = self.xp
        self._move_center(i)
        a, b = self.A[i], self.A[i + 1]
        l, r = a.shape[0], b.shape[2]
        theta = xp.tensordot(a, b, axes=(2, 0))  # l,s,t,r
        G = xp.asarray(U, dtype=self.dtype).reshape(2, 2, 2, 2)
        theta = xp.einsum("abst,lstr->labr", G, theta).reshape(l * 2, 2 * r)
        u, s, vh = xp.linalg.svd(theta, full_matrices=False)
        s_h = self.device.to_host(s)
        total = float(np.sum(s_h**2))
        keep = int(np.sum(s_h > self.cutoff * s_h[0])) if s_h[0] > 0 else 1
        keep = max(1, min(keep, self.max_bond))
        eps = float(np.sum(s_h[keep:] ** 2)) / total if total > 0 else 0.0
        self.discarded += eps
        # 2 - 2 sqrt(1 - eps), written to keep precision at tiny eps
        self.norm_error += float(np.sqrt(2 * eps / (1 + np.sqrt(max(0.0, 1 - eps)))))
        self.angle_error += float(np.arcsin(np.sqrt(min(1.0, eps))))
        u, s, vh = u[:, :keep], s[:keep], vh[:keep]
        s = s / xp.sqrt(xp.sum(s**2))  # renormalize after truncation
        self.A[i] = u.reshape(l, 2, keep)
        self.A[i + 1] = (s[:, None] * vh).reshape(keep, 2, r)
        self.center = i + 1
        self.max_bond_seen = max(self.max_bond_seen, keep)

    def apply_2q(self, U, q0: int, q1: int):
        U = np.asarray(U)
        if q0 > q1:
            U = U.reshape(2, 2, 2, 2).transpose(1, 0, 3, 2).reshape(4, 4)
            q0, q1 = q1, q0
        # route q1 next to q0 with swaps, apply, route back
        for j in range(q1 - 1, q0, -1):
            self.apply_2q_adjacent(_SWAP, j)
        self.apply_2q_adjacent(U, q0)
        for j in range(q0 + 1, q1):
            self.apply_2q_adjacent(_SWAP, j)

    def apply(self, op: Op):
        U = op.matrix()
        if len(op.qubits) == 1:
            self.apply_1q(U, op.qubits[0])
        elif len(op.qubits) == 2:
            self.apply_2q(U, *op.qubits)
        else:
            raise ValueError("decompose 3+ qubit gates first")

    def run(self, circ: Circuit):
        ops = decompose_to_2q(circ).ops
        for i, op in enumerate(ops):
            checkpoint(i, len(ops))
            self.apply(op)
        return self

    @property
    def fidelity_estimate(self) -> float:
        return float(max(0.0, 1.0 - self.discarded))

    @property
    def fidelity_lower_bound(self) -> float:
        """Rigorous lower bound on |<exact|mps>|^2: cos^2 of the summed truncation angles. It is
        never below the chordal form (1 - norm_error^2 / 2)^2, since sin is subadditive."""
        return float(np.cos(self.angle_error) ** 2) if self.angle_error < np.pi / 2 else 0.0

    # -- readout -------------------------------------------------------------------------
    def expectation(self, obs) -> float:
        xp = self.xp
        obs = PauliSum.parse(obs)
        total = 0.0
        for c, ps in obs.terms:
            if not ps:
                total += c
                continue
            lo, hi = min(ps), max(ps)
            self._move_center(lo)  # left of lo is left-canonical -> identity env
            E = None
            for i in range(lo, hi + 1):
                a = self.A[i]
                op = xp.asarray(_P1[ps.get(i, "I")], dtype=self.dtype)
                if E is None:
                    E = xp.einsum("asc,st,atd->cd", a.conj(), op, a)
                else:
                    E = xp.einsum("ab,asc,st,btd->cd", E, a.conj(), op, a)
            # right of hi: sites hi+1.. are right-canonical -> trace
            total += c * float(self.device.to_host(xp.real(xp.trace(E))))
        return total

    def amplitude(self, bitstring: str) -> complex:
        v = self.xp.ones((1,), dtype=self.dtype)
        for i, b in enumerate(bitstring):
            v = v @ self.A[i][:, int(b), :]
        return complex(self.device.to_host(v[0]))

    def sample(self, shots: int, seed: int | None = None) -> dict[str, int]:
        xp = self.xp
        rng = np.random.default_rng(seed)
        self._move_center(0)
        L = xp.ones((shots, 1), dtype=self.dtype)
        bits = np.zeros((shots, self.n), dtype=np.uint8)
        for i in range(self.n):
            a = self.A[i]
            v0 = L @ a[:, 0, :]
            v1 = L @ a[:, 1, :]
            p0 = self.device.to_host(xp.sum(xp.abs(v0) ** 2, axis=1))
            p1 = self.device.to_host(xp.sum(xp.abs(v1) ** 2, axis=1))
            pick = rng.random(shots) * (p0 + p1) >= p0
            bits[:, i] = pick
            pk = xp.asarray(pick)[:, None]
            norm = xp.asarray(np.sqrt(np.where(pick, p1, p0)))[:, None]
            L = xp.where(pk, v1, v0) / norm
        counts: dict[str, int] = {}
        for row in bits:
            s = "".join(map(str, row))
            counts[s] = counts.get(s, 0) + 1
        return counts
