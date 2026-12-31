"""Truncated MPS vs exact state vector. Run: .venv/bin/python bench/experiments/mps_fidelity.py [--sizes ...]

For each case: true fidelity |<exact|mps>|^2 against the reported estimate 1 - sum(eps), the
chordal lower bound used first (F chord) and the angle bound MPS reports (F lb), and
the true expectation error against the reported estimate and rigorous bound.
"""
from __future__ import annotations

import argparse
import math
import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 2)[0])
import qtless as ql  # noqa: E402
from qtless.examples import kicked_ising  # noqa: E402
from qtless.mps import MPS  # noqa: E402

DEV = ql.get_device("gpu")
xp = DEV.xp


class TrackedMPS(MPS):
    """MPS that also records each truncation's relative discarded weight."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.eps = []

    def apply_2q_adjacent(self, U, i):
        before = self.discarded
        super().apply_2q_adjacent(U, i)
        if self.discarded > before:
            self.eps.append(self.discarded - before)


def dense(m):
    """Contract the MPS to a state vector, qubit 0 most significant."""
    t = m.A[0].reshape(2, -1)
    for a in m.A[1:]:
        t = xp.tensordot(t, a, axes=(1, 0)).reshape(-1, a.shape[2])
    return t.reshape(-1)


def obs_value(psi, n, q, kind):
    """<Z_q> or <X_q X_q+1> on a dense vector without building operators."""
    v = psi.reshape(1 << q, 2, -1)
    if kind == "Z":
        p = xp.abs(v) ** 2
        return float((p[:, 0].sum() - p[:, 1].sum()).real)
    w = psi.reshape(1 << q, 2, 2, -1)
    flipped = w[:, ::-1, ::-1]
    return float(xp.vdot(w, flipped).real)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[24, 26, 28])
    a = ap.parse_args()
    print(f"{'circuit':<14} {'n':>3} {'chi':>4} {'#tr':>5} {'F true':>8} {'F est':>8} {'F chord':>8} {'F lb':>8} "
          f"{'obs':>6} {'err true':>9} {'err est':>9} {'err bnd':>9}")
    for n in a.sizes:
        cases = [("random d8", ql.random_circuit(n, 8, seed=n)),
                 ("kicked 1D t6", kicked_ising(1, n, 6, 0.7))]
        for name, c in cases:
            ex = ql.StateVector(n, DEV, dtype=np.complex128).run(c).psi
            for chi in (8, 16, 32):
                m = TrackedMPS(n, max_bond=chi, device=DEV).run(c)
                psi = dense(m)
                f_true = float(abs(xp.vdot(ex, psi)) ** 2)
                f_est = m.fidelity_estimate
                d = sum(math.sqrt(max(0.0, 2 - 2 * math.sqrt(1 - e))) for e in m.eps)
                f_chord = (1 - d * d / 2) ** 2 if d * d < 2 else 0.0
                f_lb = m.fidelity_lower_bound
                assert f_lb >= f_chord - 1e-12 and f_lb <= f_true + 1e-9
                for q, kind in ((n // 2, "Z"), (n // 2 - 1, "XX")):
                    err = abs(obs_value(ex, n, q, kind) - obs_value(psi, n, q, kind))
                    est = 2 * math.sqrt(m.discarded)
                    bnd = 2 * math.sqrt(max(0.0, 1 - f_lb))
                    print(f"{name:<14} {n:>3} {chi:>4} {len(m.eps):>5} {f_true:>8.4f} {f_est:>8.4f} {f_chord:>8.4f} {f_lb:>8.4f} "
                          f"{kind + str(q):>6} {err:>9.2e} {est:>9.2e} {min(bnd, 2):>9.2e}", flush=True)
                del psi, m
            del ex
            xp.get_default_memory_pool().free_all_blocks()


if __name__ == "__main__":
    main()
