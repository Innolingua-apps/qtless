"""Gate-fusion width sweep. Run: .venv/bin/python bench/experiments/fusion_sweep.py [--sizes 26 28 30]

For each circuit family and size, times StateVector.run() for max_fuse 2..6 on the default
GPU engine, split into host-side fusion and device time. Best of --repeat runs.
"""
from __future__ import annotations

import argparse
import sys
import time

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0])
import qtless as ql  # noqa: E402
from qtless.examples import qaoa, qft  # noqa: E402
from qtless.statevector import fuse  # noqa: E402

DEV = ql.get_device("gpu")
FAMILIES = {
    "random d20": lambda n: (ql.random_circuit(n, 20, seed=n), None),
    "qft": lambda n: (qft(n), None),
    "qaoa p4": lambda n: (qaoa(n, 4), {f"{p}{i}": 0.1 * i for i in range(1, 5) for p in ("gamma", "beta")}),
}


def sync():
    DEV.xp.cuda.Device().synchronize()


def time_run(n, c, binding, width, repeat):
    t0 = time.perf_counter()
    blocks = fuse(c.ops, width, binding)
    t_fuse = time.perf_counter() - t0
    sv = ql.StateVector(n, DEV, max_fuse=width)
    best = float("inf")
    for _ in range(repeat):
        sv.reset()
        sync()
        t0 = time.perf_counter()
        for qs, U in blocks:
            sv.apply_matrix(U, qs)
        sync()
        best = min(best, time.perf_counter() - t0)
    del sv
    DEV.xp.get_default_memory_pool().free_all_blocks()
    return len(blocks), t_fuse, best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[26, 28, 30])
    ap.add_argument("--widths", type=int, nargs="+", default=[2, 3, 4, 5, 6])
    ap.add_argument("--repeat", type=int, default=3)
    a = ap.parse_args()
    engine = ql.StateVector(2, DEV).engine
    print(f"engine {engine} on {DEV.name}; times in s (fuse = host-side fusion, run = device)")
    print(f"{'family':<11} {'n':>3} {'gates':>6} " + " ".join(f"{'w' + str(w):>18}" for w in a.widths))
    for fam, build in FAMILIES.items():
        for n in a.sizes:
            c, binding = build(n)
            cells = []
            for w in a.widths:
                nb, tf, tr = time_run(n, c, binding, w, a.repeat)
                cells.append(f"{nb:>5}b {tf:5.2f}+{tr:6.3f}")
            print(f"{fam:<11} {n:>3} {len(c):>6} " + " ".join(f"{x:>18}" for x in cells), flush=True)


if __name__ == "__main__":
    main()
