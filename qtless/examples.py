"""Example circuits for the web app, generated as OpenQASM with tunable knobs. The builders `ghz`,
`qft`, `qaoa` and `kicked_ising` are also what bench/ and the tests build their circuits from."""
from __future__ import annotations

import math

from .circuit import Circuit, Param, random_circuit
from .qasm import dumps


def ghz(n: int) -> Circuit:
    c = Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    return c


def qft(n: int) -> Circuit:
    c = Circuit(n)
    for q in range(0, n, 2):
        c.x(q)
    for j in range(n):
        c.h(j)
        for k in range(j + 1, n):
            c.cp(math.pi / 2 ** (k - j), k, j)
    for q in range(n // 2):
        c.swap(q, n - 1 - q)
    return c


def qaoa(n: int, layers: int) -> Circuit:
    c = Circuit(n)
    for q in range(n):
        c.h(q)
    for layer in range(layers):
        g, b = Param(f"gamma{layer + 1}" if layers > 1 else "gamma"), Param(f"beta{layer + 1}" if layers > 1 else "beta")
        for q in range(n):
            c.rzz(2 * g, q, (q + 1) % n)
        for q in range(n):
            c.rx(2 * b, q)
    return c


def kicked_ising(rows: int, cols: int, steps: int, theta_h: float) -> Circuit:
    n = rows * cols
    c = Circuit(n)
    edges = [(r * cols + k, r * cols + k + 1) for par in (0, 1) for r in range(rows) for k in range(par, cols - 1, 2)]
    edges += [(r * cols + k, (r + 1) * cols + k) for par in (0, 1) for r in range(par, rows - 1, 2) for k in range(cols)]
    for _ in range(steps):
        for q in range(n):
            c.rx(theta_h, q)
        for a, b in edges:
            c.rzz(-math.pi / 2, a, b)
    return c


EXAMPLES = {
    "bell": {
        "title": "Bell pair",
        "description": "Two entangled qubits. The smallest interesting circuit.",
        "knobs": {},
        "build": lambda k: ghz(2),
        "observable": lambda k: "Z0 Z1",
        "shots": 1000,
    },
    "ghz": {
        "title": "GHZ state",
        "description": "All-Clifford, so it scales to thousands of qubits on the stabilizer engine.",
        "knobs": {"qubits": [5, 2, 5000]},
        "build": lambda k: ghz(k["qubits"]),
        "observable": lambda k: f"Z0 Z{k['qubits'] - 1}",
        "shots": 1000,
    },
    "qft": {
        "title": "Quantum Fourier transform",
        "description": "QFT applied to |1010...>.",
        "knobs": {"qubits": [6, 2, 30]},
        "build": lambda k: qft(k["qubits"]),
        "observable": lambda k: "X0",
        "shots": 1000,
    },
    "qaoa": {
        "title": "QAOA MaxCut (ring)",
        "description": "Symbolic gamma/beta parameters: drag the sliders or sweep them.",
        "knobs": {"qubits": [8, 3, 30], "layers": [1, 1, 4]},
        "build": lambda k: qaoa(k["qubits"], k["layers"]),
        "observable": lambda k: " + ".join(f"0.5*Z{q} Z{(q + 1) % k['qubits']}" for q in range(k["qubits"])),
        "shots": None,
    },
    "kicked_ising": {
        "title": "Kicked Ising (IBM utility-style)",
        "description": "Wide 2-D lattice. Past ~33 qubits the planner switches away from the state vector.",
        "knobs": {"rows": [6, 1, 20], "cols": [8, 2, 20], "steps": [3, 1, 20]},
        "build": lambda k: kicked_ising(k["rows"], k["cols"], k["steps"], 0.4),
        "observable": lambda k: f"Z{(k['rows'] // 2) * k['cols'] + k['cols'] // 2}",
        "shots": None,
    },
    "random": {
        "title": "Random circuit",
        "description": "Random rotations plus brickwork CZ: hard for everything except the state vector.",
        "knobs": {"qubits": [12, 2, 40], "depth": [10, 1, 60]},
        "build": lambda k: random_circuit(k["qubits"], k["depth"], seed=1),
        "observable": lambda k: "Z0",
        "shots": 1000,
    },
}


def listing() -> list[dict]:
    return [{"id": i, "title": e["title"], "description": e["description"],
             "knobs": {n: {"default": v[0], "min": v[1], "max": v[2]} for n, v in e["knobs"].items()}}
            for i, e in EXAMPLES.items()]


def build(example_id: str, knobs: dict | None = None) -> dict:
    e = EXAMPLES[example_id]
    k = {}
    for name, (default, lo, hi) in e["knobs"].items():
        v = int((knobs or {}).get(name, default))
        k[name] = max(lo, min(hi, v))
    circ = e["build"](k)
    return {"qasm": dumps(circ), "observable": e["observable"](k), "shots": e["shots"], "knobs": k}
