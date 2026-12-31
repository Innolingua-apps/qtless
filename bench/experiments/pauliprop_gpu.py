"""Pauli propagation, CPU against GPU and the gpu_from switch-over.

127-qubit kicked Ising (rx 0.8, rzz -pi/4 brickwork), observable Z63. Seconds per run, warm.
Usage: python bench/experiments/pauliprop_gpu.py
"""
import time

import numpy as np

import qtless as ql
from qtless import PauliPropagator


def kicked_ising(n, steps, theta=0.8, jz=-np.pi / 4):
    c = ql.Circuit(n)
    for _ in range(steps):
        for q in range(n):
            c.rx(theta, q)
        for start in (0, 1):
            for q in range(start, n - 1, 2):
                c.rzz(jz, q, q + 1)
    return c


if __name__ == "__main__":
    PauliPropagator(127, min_coeff=1e-5, device="gpu").expectation(kicked_ising(127, 6), "Z63")  # compile kernels
    runs = [("cpu", None), ("gpu", None), ("gpu", 20_000), ("gpu", 100_000), ("gpu", 300_000)]
    print("steps min_coeff peak_terms " + " ".join(f"{d}/{g}" for d, g in runs))
    for steps, mc in [(4, 1e-5), (6, 1e-5), (6, 1e-6), (8, 1e-5), (8, 1e-6)]:
        c, row = kicked_ising(127, steps), []
        for dev, g in runs:
            t = time.perf_counter()
            r = PauliPropagator(127, min_coeff=mc, device=dev, gpu_from=g).expectation(c, "Z63")
            row.append(f"{time.perf_counter() - t:.2f}")
        print(steps, mc, r.max_terms, " ".join(row), flush=True)
