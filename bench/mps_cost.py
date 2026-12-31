"""Calibrate the planner's MPS time model: measured seconds against planner.mps_work.

    .venv/bin/python bench/mps_cost.py [--device gpu] [--cap 150]

Fits seconds ~ a * steps + b * work (work = sum of (2 chi)^1.5) and prints the ratio measured / model per case.
"""
from __future__ import annotations

import argparse
import time

import numpy as np

import qtless as ql
from qtless import families, jobs
from qtless.planner import mps_work

CASES = [
    ("heavy_hex 1 step", lambda: families.build({"family": "kicked_ising", "lattice": "heavy_hex", "steps": 1,
                                                  "theta_h": 0.8}), (16, 64, 256)),
    ("heavy_hex 2 steps", lambda: families.build({"family": "kicked_ising", "lattice": "heavy_hex", "steps": 2,
                                                   "theta_h": 0.8}), (16, 64, 128)),
    ("heavy_hex 3 steps", lambda: families.build({"family": "kicked_ising", "lattice": "heavy_hex", "steps": 3,
                                                   "theta_h": 0.8}), (16, 64)),
    ("line 60, 10 steps", lambda: families.build({"family": "kicked_ising", "n": 60, "steps": 10,
                                                   "theta_h": 0.8}), (64, 128, 256)),
    ("grid 6x6, 4 steps", lambda: families.build({"family": "kicked_ising", "lattice": "grid", "rows": 6,
                                                   "cols": 6, "steps": 4, "theta_h": 0.8}), (32, 128)),
    ("random 30x8", lambda: ql.random_circuit(30, 8, seed=1), (64, 256)),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="gpu")
    ap.add_argument("--cap", type=float, default=150.0)
    a = ap.parse_args()
    rows = []
    ql.simulate(ql.random_circuit(8, 4, seed=0), "Z0", method="mps", max_bond=8, device=a.device)  # warm-up
    for name, build, bonds in CASES:
        c = build()
        obs = f"Z{c.num_qubits // 2}"
        for chi in bonds:
            steps, work = mps_work(c, chi)
            t = time.perf_counter()
            try:
                jobs.Job(timeout=a.cap).run(lambda: ql.simulate(c, obs, method="mps", max_bond=chi,
                                                                 device=a.device))
                secs, done = time.perf_counter() - t, True
            except jobs.TimedOut:
                secs, done = time.perf_counter() - t, False
            rows.append((name, chi, steps, work, secs, done))
            print(f"{name:20} chi {chi:4} steps {steps:6} work {work:9.3g} {secs:7.1f}s"
                  f"{'' if done else ' (timed out)'}", flush=True)
    fit = [r for r in rows if r[5]]
    A = np.array([[r[2], r[3]] for r in fit])
    y = np.array([r[4] for r in fit])
    coef, *_ = np.linalg.lstsq(A / y[:, None], np.ones(len(y)), rcond=None)  # relative error fit
    print(f"\nseconds ~ {coef[0]:.3g} * steps + {coef[1]:.3g} * work")
    for name, chi, steps, work, secs, done in rows:
        model = coef[0] * steps + coef[1] * work
        print(f"{name:20} chi {chi:4} measured {secs:7.1f}s{'+' if not done else ' '} model {model:8.1f}s "
              f"ratio {secs / model:5.2f}")


if __name__ == "__main__":
    main()
