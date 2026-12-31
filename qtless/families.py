"""Circuit families by name, so a model can ask for "kicked Ising on heavy-hex, 20 steps"
instead of writing out thousands of gates.

`build(spec)` takes {"family": name, ...arguments}; angles are numbers or expressions in
symbolic parameters ("theta", "2*gamma"), which `params` binds later.
"""
from __future__ import annotations

import math

from .circuit import Circuit, Param

MAX_QUBITS = 100_000
MAX_STEPS = 10_000


class FamilyError(ValueError):
    pass


def heavy_hex_127() -> list[tuple[int, int]]:
    """Coupling map of IBM's 127-qubit Eagle: rows of 14, 15, 15, 15, 15, 15, 14 qubits, joined by
    4 bridge qubits per gap (at columns 0, 4, 8, 12 after even rows, 2, 6, 10, 14 after odd ones);
    the first row covers columns 0-13, the last columns 1-14. 144 edges."""
    rows, bridges, q = [], [], 0  # rows[r]: column -> qubit; bridges: (qubit, row above, column)
    for r in range(7):
        cols = range(14) if r == 0 else range(1, 15) if r == 6 else range(15)
        rows.append({c: q + i for i, c in enumerate(cols)})
        q += len(cols)
        if r < 6:
            for c in (0, 4, 8, 12) if r % 2 == 0 else (2, 6, 10, 14):
                bridges.append((q, r, c))
                q += 1
    edges = [(row[c], row[c + 1]) for row in rows for c in row if c + 1 in row]
    for b, r, c in bridges:
        edges += [(rows[r][c], b), (b, rows[r + 1][c])]
    return edges


def _angle(v, name):
    if isinstance(v, bool) or v is None:
        raise FamilyError(f"{name} must be a number or an expression such as 'theta'")
    if isinstance(v, (int, float)):
        return float(v)
    from . import qasm

    try:
        return qasm._to_param(qasm._Expr(str(v), 0).parse())
    except Exception:  # noqa: BLE001 - any parse failure is the caller's input
        raise FamilyError(f"{name}={v!r} is not a number or an expression in parameters") from None


def _int(spec, name, lo, hi, default=None):
    v = spec.get(name, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise FamilyError(f"{name} must be an integer from {lo} to {hi}")
    return v


def ghz(spec) -> Circuit:
    n = _int(spec, "n", 2, MAX_QUBITS)
    c = Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    return c


def _graph(spec, n_default=None):
    if "edges" in spec:
        edges = spec["edges"]
        try:
            edges = [(int(a), int(b)) for a, b in edges]
        except (TypeError, ValueError):
            raise FamilyError("edges must be a list of [a, b] qubit pairs") from None
        if not edges or any(a == b or min(a, b) < 0 for a, b in edges):
            raise FamilyError("edges must be distinct, non-negative qubit pairs")
        return max(max(e) for e in edges) + 1, edges
    graph = spec.get("graph", "ring")
    if isinstance(graph, dict):
        raise FamilyError(f"graph must be a name ('ring', 'line', 'complete' or 'heavy_hex'), not an object with "
                          f"{', '.join(repr(k) for k in graph)}; put 'edges' or 'n' at the top level")
    if graph == "heavy_hex":
        return 127, heavy_hex_127()
    n = _int(spec, "n", 2, MAX_QUBITS, n_default)
    if graph == "ring":
        return n, [(q, (q + 1) % n) for q in range(n)] if n > 2 else [(0, 1)]
    if graph == "line":
        return n, [(q, q + 1) for q in range(n - 1)]
    if graph == "complete":
        if n > 64:
            raise FamilyError("graph='complete' takes at most 64 nodes")
        return n, [(a, b) for a in range(n) for b in range(a + 1, n)]
    raise FamilyError(f"graph must be 'ring', 'line', 'complete' or 'heavy_hex' (or give edges), got {graph!r}")


def qaoa_maxcut(spec) -> Circuit:
    n, edges = _graph(spec)
    layers = _int(spec, "layers", 1, 100, 1)
    c = Circuit(n)
    for q in range(n):
        c.h(q)
    for layer in range(layers):
        sfx = f"{layer + 1}" if layers > 1 else ""
        g, b = Param(f"gamma{sfx}"), Param(f"beta{sfx}")
        for a, bq in edges:
            c.rzz(2 * g, a, bq)
        for q in range(n):
            c.rx(2 * b, q)
    return c


def kicked_ising(spec) -> Circuit:
    lattice = spec.get("lattice", "line")
    if lattice == "line":
        n = _int(spec, "n", 2, MAX_QUBITS)
        edges = [(q, q + 1) for q in range(0, n - 1, 2)] + [(q, q + 1) for q in range(1, n - 1, 2)]
    elif lattice == "grid":
        rows, cols = _int(spec, "rows", 1, 1000), _int(spec, "cols", 1, 1000)
        n = rows * cols
        if n < 2:
            raise FamilyError("a grid needs at least 2 qubits")
        edges = [(r * cols + k, r * cols + k + 1) for par in (0, 1) for r in range(rows)
                 for k in range(par, cols - 1, 2)]
        edges += [(r * cols + k, (r + 1) * cols + k) for par in (0, 1) for r in range(par, rows - 1, 2)
                  for k in range(cols)]
    elif lattice == "heavy_hex":
        n, edges = 127, heavy_hex_127()
    else:
        raise FamilyError(f"lattice must be 'line', 'grid' or 'heavy_hex', got {lattice!r}")
    steps = _int(spec, "steps", 1, MAX_STEPS)
    theta_h = _angle(spec.get("theta_h"), "theta_h")
    theta_j = _angle(spec.get("theta_j", -math.pi / 2), "theta_j")
    c = Circuit(n)
    for _ in range(steps):
        for q in range(n):
            c.rx(theta_h, q)
        for a, b in edges:
            c.rzz(theta_j, a, b)
    return c


FAMILIES = {
    "ghz": (ghz, "n"),
    "qaoa_maxcut": (qaoa_maxcut, "graph ('ring'|'line'|'complete'|'heavy_hex') with n, or edges [[a,b],...]; "
                                 "layers (default 1); parameters gamma, beta (gamma1, beta1, ... when layers > 1)"),
    "kicked_ising": (kicked_ising, "lattice ('line' with n | 'grid' with rows, cols | 'heavy_hex', 127 qubits); "
                                   "steps; theta_h; theta_j (default -pi/2). Each step: rx(theta_h) on every "
                                   "qubit, then rzz(theta_j) on every edge"),
}


def build(spec: dict) -> Circuit:
    name = spec.get("family")
    if name not in FAMILIES:
        raise FamilyError(f"unknown family {name!r}; known: {', '.join(FAMILIES)}")
    return FAMILIES[name][0](spec)
