"""Runs of diagonal gates as one phase multiply, and a Z-only observable as one diagonal.

Every gate in DIAGONAL is diag(exp(i a(t))) with a linear in its angle t: a = t * k + c. With
t = scale * theta + offset (circuit.Param), a run of such gates is diag(exp(i A)) with

    A(x) = sum_theta theta * S_theta(x) + C(x),

where S_theta and C are sums of each gate's k and c over the basis states x. They depend only on
the run's gates, so they are built once (one broadcast add per gate) and kept; each application
is then one exp and one multiply over the state instead of one pass per gate. In the adjoint
gradient dU/dtheta = i S_theta U, so d<O>/dtheta = -2 Im sum_x conj(lam) S_theta psi_after.
"""
from __future__ import annotations

from functools import cache

import numpy as np

from .circuit import Op, Param
from .gates import GATES

DIAGONAL = frozenset({"i", "z", "s", "sdg", "t", "tdg", "cz", "rz", "p", "rzz", "crz", "cp"})
MIN_RUN = 2  # a lone diagonal gate is no cheaper as a phase vector


@cache
def _slope_and_base(name: str) -> tuple[np.ndarray, np.ndarray]:
    """(k, c) with diag = exp(i (t k + c)) for the gate's angle t (k = 0 for a fixed gate)."""
    g = GATES[name]
    if g.num_params == 0:
        return np.zeros(1 << g.num_qubits), np.angle(np.diag(g.matrix()))
    d, dd = np.diag(g.matrix(0.0)), np.diag(g.dmatrix(0.0))
    return (dd / d).imag, np.angle(d)


def _add(T, xp, vec: np.ndarray, qubits: tuple[int, ...], n: int):
    """T (shape (2,) * n) += vec spread over the given qubits (qubit 0 is the most significant bit)."""
    k = len(qubits)
    v = vec.reshape((2,) * k).transpose(np.argsort(qubits))
    shape = [1] * n
    for q in qubits:
        shape[q] = 2
    T += xp.asarray(v.reshape(shape))


class Run:
    """A run of diagonal gates with its S_theta and C arrays on the device, kept in `real` (the
    state's real precision, so a complex64 state never computes in FP64)."""

    def __init__(self, ops: tuple[Op, ...], n: int, xp, real=np.float64):
        self.xp, self.n = xp, n
        S: dict[str, object] = {}
        C = xp.zeros((2,) * n, dtype=np.float64)
        for op in ops:
            k, c = _slope_and_base(op.name)
            if not op.params:
                _add(C, xp, c, op.qubits, n)
                continue
            t = op.params[0]
            if isinstance(t, Param):
                if t.name not in S:
                    S[t.name] = xp.zeros((2,) * n, dtype=np.float64)
                _add(S[t.name], xp, t.scale * k, op.qubits, n)
                _add(C, xp, t.offset * k + c, op.qubits, n)
            else:
                _add(C, xp, float(t) * k + c, op.qubits, n)
        self.S = {name: a.reshape(-1).astype(real, copy=False) for name, a in S.items()}
        self.C = C.reshape(-1).astype(real, copy=False)

    @staticmethod
    def arrays(ops) -> int:
        """How many 2^n float64 arrays a run of these gates keeps."""
        return 1 + len({op.params[0].name for op in ops if op.params and isinstance(op.params[0], Param)})

    def phase(self, binding, dtype):
        xp = self.xp
        A = self.C
        for name, S in self.S.items():
            theta = np.asarray(binding[name], dtype=self.C.dtype)
            A = A + (xp.asarray(theta)[..., None] if theta.ndim else float(theta)) * S
        return xp.exp(A.astype(dtype) * 1j)

    def gradients(self, lam, psi) -> dict[str, object]:
        """d<O>/dtheta for each parameter of the run, with psi the state just after it."""
        xp = self.xp
        v = xp.conj(lam) * psi
        return {name: -2 * xp.imag(xp.sum(v * S, axis=-1)) for name, S in self.S.items()}


def runs(ops, n: int, budget_bytes: float, x_runs: bool = False) -> list[tuple[str, tuple[Op, ...]]]:
    """Split ops into ("ops", ...) and ("diag", ...) segments; a diagonal segment is a run of at
    least MIN_RUN diagonal gates whose arrays fit in budget_bytes. With x_runs, a run of rx gates
    is an ("xdiag", ...) segment: rx(t) = H rz(t) H, so the run is H on its qubits, a diagonal run
    of rz, then H again (cheaper in the adjoint pass than gate by gate)."""
    out: list[tuple[str, tuple[Op, ...]]] = []
    pending: list[Op] = []
    run: list[Op] = []
    kind = None

    def close():
        nonlocal pending
        if len(run) >= MIN_RUN and Run.arrays(run) * (1 << n) * 8 <= budget_bytes:
            if pending:
                out.append(("ops", tuple(pending)))
                pending = []
            out.append((kind, tuple(run)))
        else:
            pending += run
        run.clear()

    for op in ops:
        k = "diag" if op.name in DIAGONAL else "xdiag" if x_runs and op.name == "rx" else None
        if k != kind:
            close()
            kind = k
        (run if k else pending).append(op)
    close()
    if pending:
        out.append(("ops", tuple(pending)))
    return out


def as_rz(ops) -> tuple[Op, ...]:
    """The rz gates whose run, between H layers, is this run of rx gates."""
    return tuple(Op("rz", op.qubits, op.params) for op in ops)


def observable_diagonal(obs, n: int, xp, real=np.float64):
    """The diagonal of a Z-only Pauli sum as a 2^n array of `real`, else None."""
    if not obs.terms or any(p != "Z" for _, ps in obs.terms for p in ps.values()):
        return None
    if any(np.imag(c) != 0 for c, _ in obs.terms):
        return None
    D = xp.zeros((2,) * n, dtype=np.float64)
    z = np.array([1.0, -1.0])
    for c, ps in obs.terms:
        qs = tuple(sorted(ps))
        if not qs:
            D += float(np.real(c))
            continue
        vec = np.ones(1)
        for _ in qs:
            vec = np.kron(vec, z)
        _add(D, xp, float(np.real(c)) * vec, qs, n)
    return D.reshape(-1).astype(real, copy=False)
