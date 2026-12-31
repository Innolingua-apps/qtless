"""Exact classical references, so approximation ratios come from the tools.

* `maxcut(edges)`: the maximum cut of a weighted graph. Exhaustive (vectorised, one node
  fixed) up to EXHAUSTIVE_MAX nodes; branch and bound above that, finishing each branch
  exhaustively once few nodes are left, up to MAXCUT_MAX nodes. A search that runs out of
  time says so and returns the bounds it proved.
* `ground_energy(observable)`: the lowest eigenvalue of a Pauli sum by restarted Lanczos
  with full reorthogonalisation, on the GPU when there is one. The residual norm
  ||H x - E x|| bounds the distance from E to an eigenvalue of H.

numpy (and cupy when present) only.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from .device import get_device
from .jobs import checkpoint
from .pauli import PauliSum

EXHAUSTIVE_MAX = 26  # nodes: 2^25 assignments, a few seconds
LEAF_NODES = 16  # branch and bound finishes a branch exhaustively when this many are left
MAXCUT_MAX = 40
CHUNK = 1 << 18


@dataclass
class MaxCutResult:
    value: float  # best cut found
    upper_bound: float  # proven: no cut is larger (== value when optimal)
    optimal: bool
    assignment: str  # one bit per node, node 0 leftmost (the counts convention)
    method: str
    seconds: float
    notes: list[str] = field(default_factory=list)


def _graph(edges, n=None):
    E = []
    for e in edges:
        a, b = int(e[0]), int(e[1])
        w = float(e[2]) if len(e) > 2 else 1.0
        if a == b:
            raise ValueError(f"edge ({a}, {b}) is a self-loop")
        E.append((a, b, w))
    if not E:
        raise ValueError("no edges")
    n = max(n or 0, 1 + max(max(a, b) for a, b, _ in E))
    W = np.zeros((n, n))
    for a, b, w in E:
        W[a, b] += w
        W[b, a] += w
    return n, W


def _enumerate(W, fixed_lin=None, const=0.0):
    """Best of cut(x) = const + lin . x + x^T W (1 - x) over x in {0,1}^m with x[m-1] = 0
    (when no linear term breaks the symmetry) -> (value, x). Vectorised in chunks."""
    m = W.shape[0]
    lin = np.zeros(m) if fixed_lin is None else fixed_lin
    free = m - 1 if fixed_lin is None else m  # the cut is symmetric only without fixed nodes
    deg = W.sum(axis=1)
    best, best_x = -np.inf, None
    shifts = np.arange(m, dtype=np.uint64)
    for start in range(0, 1 << free, CHUNK):
        s = np.arange(start, min(start + CHUNK, 1 << free), dtype=np.uint64)
        X = ((s[:, None] >> shifts[None, :]) & np.uint64(1)).astype(np.float64)
        # x^T W (1 - x) = deg . x - x^T W x
        vals = const + X @ (lin + deg) - np.einsum("ij,ij->i", X @ W, X)
        k = int(np.argmax(vals))
        if vals[k] > best:
            best, best_x = float(vals[k]), X[k].astype(int)
    return best, best_x


def _local_search(W, x):
    x = x.copy()
    while True:
        # gain of flipping v: sum_u W[v,u] * (same side ? +1 : -1)
        same = np.where(x[None, :] == x[:, None], 1.0, -1.0)
        gain = (W * same).sum(axis=1)
        v = int(np.argmax(gain))
        if gain[v] <= 1e-12:
            return x
        x[v] ^= 1


def _cut(W, x):
    x = np.asarray(x, dtype=float)
    return float(x @ W @ (1 - x))


def maxcut(edges, n: int | None = None, time_limit: float = 60.0, exhaustive_max: int = EXHAUSTIVE_MAX
           ) -> MaxCutResult:
    """Maximum cut of the graph given as [a, b] or [a, b, weight] edges (nodes 0..n-1)."""
    t0 = time.perf_counter()
    n, W = _graph(edges, n)
    if n > MAXCUT_MAX:
        raise ValueError(f"{n} nodes is past the exact MaxCut limit ({MAXCUT_MAX})")
    if n <= exhaustive_max:
        value, x = _enumerate(W)
        return MaxCutResult(value, value, True, "".join(map(str, x)), "exhaustive",
                            time.perf_counter() - t0)
    if (W < 0).any():
        raise ValueError(f"negative weights need exhaustive search (<= {exhaustive_max} nodes)")

    # branch on nodes in BFS order from the heaviest node, so assigned nodes touch the rest
    order, seen = [], set()
    for root in np.argsort(-W.sum(axis=1)):
        if root in seen:
            continue
        queue = [int(root)]
        seen.add(int(root))
        while queue:
            v = queue.pop(0)
            order.append(v)
            for u in np.argsort(-W[v]):
                if W[v, u] > 0 and int(u) not in seen:
                    seen.add(int(u))
                    queue.append(int(u))
    Wo = W[np.ix_(order, order)]
    rng = np.random.default_rng(0)
    best_x = max((_local_search(Wo, rng.integers(0, 2, n)) for _ in range(20)), key=lambda x: _cut(Wo, x))
    best = _cut(Wo, best_x)
    depth = n - LEAF_NODES
    tail = Wo[depth:, depth:]
    inner = np.triu(Wo, 1)
    nodes, timed_out = 0, False

    # stack of (assigned prefix x[0..k-1] with x[0] = 0, cut so far)
    stack = [([0], 0.0)]
    worst_open = -np.inf  # largest bound among branches dropped by the time limit
    while stack:
        x, val = stack.pop()
        k = len(x)
        nodes += 1
        if nodes % 256 == 0:
            checkpoint(None, None)
            if time.perf_counter() - t0 > time_limit:
                timed_out = True
        xa = np.array(x, dtype=float)
        to0 = Wo[k:, :k] @ (1 - xa)  # weight from each unassigned node to side 0
        to1 = Wo[k:, :k] @ xa
        bound = val + np.maximum(to0, to1).sum() + inner[k:, k:].sum()
        if bound <= best + 1e-9:
            continue
        if timed_out:
            worst_open = max(worst_open, bound)
            continue
        if k == depth:
            # finish exhaustively: an unassigned node on side 1 gains its edges to side 0
            v, xt = _enumerate(tail, fixed_lin=to0 - to1, const=val + to1.sum())
            if v > best:
                best, best_x = v, np.concatenate([xa, xt]).astype(int)
            continue
        for side in (1, 0):  # explored first: side 0 (pushed last)
            gain = to1[0] if side == 0 else to0[0]
            stack.append((x + [side], val + gain))
    out = np.empty(n, dtype=int)
    out[order] = best_x
    notes = [f"branch and bound: {nodes} nodes"]
    if timed_out:
        notes.append(f"stopped after {time_limit:g} s: optimum is between the value and the upper bound")
    return MaxCutResult(best, max(best, worst_open) if timed_out else best, not timed_out,
                        "".join(map(str, out)), "branch and bound", time.perf_counter() - t0, notes)


@dataclass
class GroundResult:
    energy: float
    residual: float  # ||H x - E x||: E is within this of an eigenvalue of H
    num_qubits: int
    applications: int  # products H v
    converged: bool
    device: str
    notes: list[str] = field(default_factory=list)


class _PauliOperator:
    """H v for a Pauli sum, terms grouped by their X mask: (H v)[j] = sum_x d_x[j] v[j ^ x]."""

    def __init__(self, obs: PauliSum, n: int, xp):
        self.xp, self.n = xp, n
        idx = xp.arange(1 << n, dtype=xp.int64)
        groups: dict[int, list] = {}
        for c, ps in obs.terms:
            xm = zm = ny = 0
            for q, p in ps.items():
                bit = 1 << (n - 1 - q)
                xm |= bit if p in "XY" else 0
                zm |= bit if p in "ZY" else 0
                ny += p == "Y"
            groups.setdefault(xm, []).append((c, zm, ny))
        self.real = all(ny % 2 == 0 for g in groups.values() for _, _, ny in g)
        dtype = xp.float64 if self.real else xp.complex128
        self.dtype = dtype
        self.parts = []
        for xm, terms in groups.items():
            d = xp.zeros(1 << n, dtype=dtype)
            src = idx ^ xm  # (P v)[j] = i^ny (-1)^popcount(src & z) v[src], P = i^ny X^x Z^z
            for c, zm, ny in terms:
                par = src & zm
                for s in (32, 16, 8, 4, 2, 1):
                    par = par ^ (par >> s)
                sign = 1 - 2 * (par & 1)
                phase = (1j) ** ny
                d += (c * phase.real if self.real else c * phase) * sign
            self.parts.append((None if xm == 0 else src, d))

    def __call__(self, v):
        out = self.xp.zeros_like(v)
        for src, d in self.parts:
            out += d * (v if src is None else v[src])
        return out


def ground_energy(observable, num_qubits: int | None = None, device=None, tol: float = 1e-8,
                  krylov: int = 40, max_restarts: int = 100, seed: int = 0) -> GroundResult:
    """Lowest eigenvalue of the Pauli sum, by Lanczos restarted from the current Ritz vector."""
    obs = PauliSum.parse(observable)
    n = max(num_qubits or 0, obs.max_qubit() + 1)
    dev = get_device(device)
    if n > dev.max_statevector_qubits(np.complex128) - 3:
        raise ValueError(f"{n} qubits is past the Lanczos limit ({dev.max_statevector_qubits(np.complex128) - 3}"
                         f" on {dev.name}: it keeps several state vectors)")
    xp = dev.xp
    H = _PauliOperator(obs, n, xp)
    krylov = max(2, min(krylov, (1 << n)))
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(1 << n)
    if not H.real:
        v = v + 1j * rng.standard_normal(1 << n)
    v = xp.asarray(v, dtype=H.dtype)
    v /= xp.linalg.norm(v)
    applications, energy, residual, converged = 0, np.inf, np.inf, False
    for restart in range(max_restarts):
        checkpoint(restart, max_restarts)
        V, alpha, beta = [v], [], []
        for k in range(krylov):
            w = H(V[-1])
            applications += 1
            a = float(xp.real(xp.vdot(V[-1], w)))
            alpha.append(a)
            for _ in range(2):  # full reorthogonalisation, twice
                for u in V:
                    w -= xp.vdot(u, w) * u
            b = float(xp.linalg.norm(w))
            if b < 1e-12 or k == krylov - 1:
                break
            beta.append(b)
            V.append(w / b)
        T = np.diag(alpha) + np.diag(beta, 1) + np.diag(beta, -1)
        theta, Y = np.linalg.eigh(T)
        y = xp.asarray(Y[:, 0], dtype=H.dtype)
        x = sum(y[i] * V[i] for i in range(len(V)))
        x /= xp.linalg.norm(x)
        energy = float(theta[0])
        r = H(x) - energy * x
        applications += 1
        residual = float(xp.linalg.norm(r))
        v = x
        if residual < tol:
            converged = True
            break
    notes = ["E is within the residual of an eigenvalue of H; a random start makes it the lowest "
             "with probability 1, barring exact symmetry"]
    return GroundResult(energy, residual, n, applications, converged, dev.name, notes)
