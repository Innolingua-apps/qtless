"""Benchmarks. Run: python bench/bench.py [--quick]

Prints a table per method. On a machine with CuPy + a GPU, the state-vector
section runs on the GPU automatically.
"""
from __future__ import annotations

import math
import sys
import time

import numpy as np

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0])
import qtless as ql  # noqa: E402

QUICK = "--quick" in sys.argv


def timeit(f, repeat=1):
    best = float("inf")
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = f()
        best = min(best, time.perf_counter() - t)
    return best, out


def to_qiskit(c: ql.Circuit):
    from qiskit import QuantumCircuit

    n = c.num_qubits
    qc = QuantumCircuit(n)
    for op in c.ops:
        qs = [n - 1 - q for q in op.qubits]  # qtless is big-endian, qiskit little-endian
        if op.name == "u3":
            qc.u(*op.params, qs[0])
        else:
            getattr(qc, op.name)(*op.params, *qs)
    return qc


def bench_statevector():
    print("\n== exact state vector: random circuits, depth 20 (u3 + brickwork cz) ==")
    dev = ql.get_device("auto")
    print(f"device: {dev.name}")
    try:
        from qiskit import transpile
        from qiskit_aer import AerSimulator

        aer = AerSimulator(method="statevector", precision="single")
    except ImportError:
        aer = None
    print(f"{'n':>3} {'gates':>6} {'unfused s':>10} {'fused s':>9} {'inplace s':>10} {'aer(cpu) s':>11} {'|<a|b>|':>8}")
    for n in ([16, 20] if QUICK else [16, 20, 22, 24]):
        c = ql.random_circuit(n, 20, seed=n)
        t_unf, _ = timeit(lambda: ql.StateVector(n, dev, engine="reshape").run(c, fuse_gates=False))
        t_f, sv = timeit(lambda: ql.StateVector(n, dev, engine="reshape").run(c))
        t_ip, _ = timeit(lambda: ql.StateVector(n, dev, engine="inplace", max_fuse=4).run(c))
        t_aer, ov = float("nan"), float("nan")
        if aer is not None:
            qc = transpile(to_qiskit(c), aer, optimization_level=0)
            qc.save_statevector()
            t_aer, r = timeit(lambda: aer.run(qc).result())
            a = np.asarray(r.get_statevector())  # same index layout after the qubit relabel
            ov = abs(np.vdot(a, sv.statevector()))
        print(f"{n:>3} {len(c):>6} {t_unf:>10.3f} {t_f:>9.3f} {t_ip:>10.3f} {t_aer:>11.3f} {ov:>8.5f}")


def bench_stabilizer():
    print("\n== stabilizer: random Clifford circuits ==")
    print(f"{'n':>5} {'gates':>7} {'run s':>7} {'<Z0 Z_last> s':>14}")
    for n in ([100, 500] if QUICK else [100, 500, 1000, 2000]):
        rng = np.random.default_rng(0)
        c = ql.Circuit(n)
        c.h(0)
        for q in range(n - 1):
            c.cx(q, q + 1)
        for _ in range(5 * n):
            if rng.random() < 0.5:
                c.append(str(rng.choice(["h", "s", "sx"])), (int(rng.integers(n)),))
            else:
                a, b = rng.choice(n, 2, replace=False)
                c.cz(int(a), int(b))
        t, st = timeit(lambda: ql.Stabilizer(n).run(c))
        te, _ = timeit(lambda: st.expectation(f"Z0 Z{n-1}"))
        print(f"{n:>5} {len(c):>7} {t:>7.3f} {te:>14.4f}")


def kicked_ising(rows, cols, steps, theta_h, theta_j=-math.pi / 2):
    """2-D kicked Ising (the structure of IBM's 127-qubit 'utility' experiment, on a grid)."""
    n = rows * cols
    c = ql.Circuit(n)
    # four parallel layers of edges, as hardware would schedule them
    edges = [(r * cols + k, r * cols + k + 1) for par in (0, 1) for r in range(rows) for k in range(par, cols - 1, 2)]
    edges += [(r * cols + k, (r + 1) * cols + k) for par in (0, 1) for r in range(par, rows - 1, 2) for k in range(cols)]
    for _ in range(steps):
        for q in range(n):
            c.rx(theta_h, q)
        for a, b in edges:
            c.rzz(theta_j, a, b)
    return c


def bench_pauliprop():
    print("\n== wide circuits, expectation values (2-D kicked Ising, theta_J = -pi/2) ==")
    rows, cols = (6, 8) if QUICK else (11, 12)
    n = rows * cols
    mid = (rows // 2) * cols + cols // 2
    print(f"{n} qubits ({rows}x{cols} grid), observable Z_{mid}")
    print(f"{'steps':>5} {'theta_h':>8} {'method':>10} {'<Z>':>9} {'± bound':>9} {'peak terms':>11} {'s':>7}")
    for steps in ([3] if QUICK else [3, 5]):
        for th in (0.2, 0.4, 0.8):
            c = kicked_ising(rows, cols, steps, th)
            for mc in (1e-3, 1e-4):
                t, r = timeit(lambda: ql.simulate(c, f"Z{mid}", min_coeff=mc, device="rtx4090"))
                print(f"{steps:>5} {th:>8.2f} {r.plan.method:>10} {r.expectation:>9.5f} {r.error_bound:>9.2g} "
                      f"{r.info.get('peak_terms', 0):>11} {t:>7.2f}")


def bench_planner():
    print("\n== what the planner picks (budgeting for an RTX 4090, 24 GB) ==")
    cases = {
        "GHZ, 1000 qubits": (lambda: _ghz(1000), "Z0 Z999", None),
        "random, 28 qubits": (lambda: ql.random_circuit(28, 20), "Z0", None),
        "random, 60 qubits, depth 4": (lambda: ql.random_circuit(60, 4), "Z30", None),
        "kicked Ising 127q, 5 steps": (lambda: kicked_ising(127, 1, 5, 0.3), "Z63", 100),
        "kicked Ising 11x12, 5 steps": (lambda: kicked_ising(11, 12, 5, 0.3), "Z66", None),
    }
    for name, (mk, obs, shots) in cases.items():
        p = ql.make_plan(mk(), ql.PauliSum.parse(obs), shots, device="rtx4090")
        print(f"- {name:<30} -> {p.method:<11} {'exact' if p.exact else 'approx':<6} {ql.planner.fmt_bytes(p.memory_bytes):>9}  {p.reason}")


def _ghz(n):
    c = ql.Circuit(n)
    c.h(0)
    for q in range(n - 1):
        c.cx(q, q + 1)
    return c


if __name__ == "__main__":
    bench_planner()
    bench_statevector()
    bench_stabilizer()
    bench_pauliprop()
