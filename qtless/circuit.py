"""Circuit IR: a flat list of operations with optional symbolic parameters."""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from .gates import GATES, GateDef


@dataclass(frozen=True)
class Param:
    """A symbolic, linear parameter: scale * <name> + offset."""

    name: str
    scale: float = 1.0
    offset: float = 0.0

    def __mul__(self, c: float) -> Param:
        return Param(self.name, self.scale * c, self.offset * c)

    __rmul__ = __mul__

    def __add__(self, c: float) -> Param:
        return Param(self.name, self.scale, self.offset + c)

    __radd__ = __add__

    def __neg__(self) -> Param:
        return self * -1.0

    def resolve(self, values: Mapping[str, object]):
        return self.scale * np.asarray(values[self.name], dtype=float) + self.offset


ParamLike = float | Param


@dataclass(frozen=True)
class Op:
    name: str
    qubits: tuple[int, ...]
    params: tuple[ParamLike, ...] = ()

    @property
    def gate(self) -> GateDef:
        return GATES[self.name]

    @property
    def is_symbolic(self) -> bool:
        return any(isinstance(p, Param) for p in self.params)

    def values(self, binding: Mapping[str, object] | None = None) -> list:
        out = []
        for p in self.params:
            if isinstance(p, Param):
                if binding is None or p.name not in binding:
                    raise ValueError(f"unbound parameter {p.name!r} in {self.name}")
                out.append(p.resolve(binding))
            else:
                out.append(float(p))
        return out

    def matrix(self, binding: Mapping[str, object] | None = None) -> np.ndarray:
        """Gate matrix; shape (d, d), or (B, d, d) when a parameter is bound to a length-B array."""
        vals = self.values(binding)
        if not vals:
            return self.gate.matrix()
        arrs = [np.atleast_1d(v) for v in vals]
        if all(a.shape == (1,) for a in arrs) and all(np.ndim(v) == 0 for v in vals):
            return self.gate.matrix(*[float(v) for v in vals])
        B = max(a.shape[0] for a in arrs)
        arrs = [np.broadcast_to(a, (B,)) for a in arrs]
        return np.stack([self.gate.matrix(*[float(a[b]) for a in arrs]) for b in range(B)])

    def dmatrix(self, binding: Mapping[str, object] | None = None) -> np.ndarray:
        vals = self.values(binding)
        v = np.atleast_1d(vals[0])
        if np.ndim(vals[0]) == 0:
            return self.gate.dmatrix(float(vals[0]))
        return np.stack([self.gate.dmatrix(float(t)) for t in v])


@dataclass
class Circuit:
    num_qubits: int
    ops: list[Op] = field(default_factory=list)

    # -- building ---------------------------------------------------------
    def append(self, name: str, qubits: Sequence[int], params: Sequence[ParamLike] = ()) -> Circuit:
        name = name.lower()
        if name not in GATES:
            raise ValueError(f"unknown gate {name!r}")
        g = GATES[name]
        qubits = tuple(int(q) for q in qubits)
        if len(qubits) != g.num_qubits or len(set(qubits)) != len(qubits):
            raise ValueError(f"{name} needs {g.num_qubits} distinct qubits, got {qubits}")
        if any(not 0 <= q < self.num_qubits for q in qubits):
            raise ValueError(f"qubit out of range in {name}{qubits}")
        if len(params) != g.num_params:
            raise ValueError(f"{name} takes {g.num_params} parameters")
        self.ops.append(Op(name, qubits, tuple(params)))
        return self

    def __getattr__(self, name: str):
        if name in GATES:
            g = GATES[name]

            def add(*args):
                if g.num_params and len(args) < g.num_params + g.num_qubits:
                    raise ValueError(f"{name} takes {g.num_params} angle(s) then {g.num_qubits} qubit(s), "
                                     f"e.g. {name}(angle, qubit): an angle is missing (got {len(args)} argument(s))")
                params, qubits = args[: g.num_params], args[g.num_params :]
                return self.append(name, qubits, params)

            return add
        raise AttributeError(name)

    def extend(self, other: Circuit) -> Circuit:
        self.ops.extend(other.ops)
        return self

    def copy(self) -> Circuit:
        return Circuit(self.num_qubits, list(self.ops))

    # -- introspection -------------------------------------------------------
    @property
    def parameters(self) -> list[str]:
        seen: dict[str, None] = {}
        for op in self.ops:
            for p in op.params:
                if isinstance(p, Param):
                    seen[p.name] = None
        return list(seen)

    def bind(self, values: Mapping[str, float]) -> Circuit:
        """Return a circuit with every symbolic parameter replaced by a number."""
        ops = [
            Op(op.name, op.qubits, tuple(float(v) for v in op.values(values))) if op.is_symbolic else op
            for op in self.ops
        ]
        return Circuit(self.num_qubits, ops)

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for op in self.ops:
            c[op.name] = c.get(op.name, 0) + 1
        return c

    def depth(self) -> int:
        level = [0] * self.num_qubits
        for op in self.ops:
            d = max(level[q] for q in op.qubits) + 1
            for q in op.qubits:
                level[q] = d
        return max(level, default=0)

    def __len__(self) -> int:
        return len(self.ops)

    def __repr__(self) -> str:
        return f"Circuit({self.num_qubits} qubits, {len(self.ops)} ops, depth {self.depth()})"


def decompose_to_2q(circ: Circuit) -> Circuit:
    """Rewrite gates on 3+ qubits into 1- and 2-qubit gates (Clifford+T for Toffoli)."""
    out = Circuit(circ.num_qubits)
    for op in circ.ops:
        if op.name == "ccx":
            a, b, c = op.qubits
            for name, qs in [
                ("h", (c,)), ("cx", (b, c)), ("tdg", (c,)), ("cx", (a, c)), ("t", (c,)),
                ("cx", (b, c)), ("tdg", (c,)), ("cx", (a, c)), ("t", (b,)), ("t", (c,)),
                ("h", (c,)), ("cx", (a, b)), ("t", (a,)), ("tdg", (b,)), ("cx", (a, b)),
            ]:
                out.append(name, qs)
        else:
            out.ops.append(op)
    return out


def lightcone(circ: Circuit, qubits: Iterable[int] | Mapping[int, str]) -> tuple[Circuit, list[int]]:
    """Backward light cone of an observable supported on `qubits`.

    Returns the sub-circuit containing only the gates that can influence the
    observable, re-indexed onto the qubits it touches, plus the map from new
    index to original qubit. Exact: <0|U^dag O U|0> is unchanged.

    Given a Pauli string ({qubit: "X" | "Y" | "Z"}) it is also commutation-aware: it tracks
    the qubits where the evolved observable is still diagonal (only I/Z), and drops a
    diagonal gate (rz, cz, rzz, cp, ...) whose qubits are all diagonal, since it commutes.
    Conjugating by a diagonal gate keeps every qubit's I/Z pattern, so only kept
    non-diagonal gates end diagonality. A plain qubit list treats every qubit as non-diagonal.
    """
    from .gates import is_diagonal

    aware = isinstance(qubits, Mapping)
    live = set(qubits)
    offdiag = {q for q, p in qubits.items() if p.upper() != "Z"} if aware else set()
    kept: list[Op] = []
    for op in reversed(circ.ops):
        if not live.intersection(op.qubits):
            continue
        diag = is_diagonal(op.name)
        if aware and diag and offdiag.isdisjoint(op.qubits):
            continue  # commutes with the observable as evolved so far
        kept.append(op)
        live.update(op.qubits)
        if not diag:
            offdiag.update(op.qubits)
    order = sorted(live)
    remap = {q: i for i, q in enumerate(order)}
    sub = Circuit(len(order), [Op(op.name, tuple(remap[q] for q in op.qubits), op.params) for op in reversed(kept)])
    return sub, order


def random_circuit(n: int, depth: int, seed: int = 0, two_qubit: str = "cz") -> Circuit:
    """Google-style random circuit: layers of random 1q rotations + brickwork 2q gates."""
    rng = np.random.default_rng(seed)
    c = Circuit(n)
    for d in range(depth):
        for q in range(n):
            c.append("u3", (q,), tuple(float(x) for x in rng.uniform(0, 2 * math.pi, 3)))
        for q in range(d % 2, n - 1, 2):
            c.append(two_qubit, (q, q + 1))
    return c
