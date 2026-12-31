"""Pauli-propagation error data (docs/pauliprop_error_estimates.md). Run: .venv/bin/python bench/pauliprop_error.py [--out FILE]

Truncation is linear: the error of <O> is exactly sum_i c_i <P_i>, each dropped string P_i
evaluated on the state after the gates still ahead of it (PauliPropagator.on_drop gives the
step). For known-answer cases (exact state vector on the GPU) this records, per min_coeff:
the true error, the rigorous bound (sum |c_i|), the L2 norm of the dropped c_i, and exact
<P_i> for a |c|-weighted sample of drops.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import defaultdict

import numpy as np

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0])
import qtless as ql  # noqa: E402
from qtless.circuit import decompose_to_2q  # noqa: E402
from qtless.examples import kicked_ising  # noqa: E402
from qtless.pauliprop import PauliPropagator  # noqa: E402

DEV = ql.get_device("gpu")
SAMPLES = 400


def cases(sizes):
    for n in sizes:
        mid = n // 2
        yield "kicked 1D t5 θ=0.7", n, kicked_ising(1, n, 5, 0.7), {f"Z{mid}": 1.0}
        rows = 4
        cols = n // rows
        yield f"kicked {rows}x{cols} t4 θ=0.3", n, kicked_ising(rows, cols, 4, 0.3), {f"Z{(rows // 2) * cols + cols // 2}": 1.0}
        yield "random d4", n, ql.random_circuit(n, 4, seed=n), {f"Z{mid} Z{mid + 1}": 1.0, f"X{mid - 1}": 0.5}


def label(x, z, n):
    terms = []
    for q in range(n):
        xb, zb = (int(x[q >> 6]) >> (q & 63)) & 1, (int(z[q >> 6]) >> (q & 63)) & 1
        if xb or zb:
            terms.append(("Y" if xb and zb else "X" if xb else "Z") + str(q))
    return " ".join(terms)


def run_case(name, n, circ, obs, min_coeff, rng):
    circ = decompose_to_2q(circ)
    drops = []
    pp = PauliPropagator(n, min_coeff=min_coeff,
                         on_drop=lambda step, X, Z, c: drops.append((step, X.copy(), Z.copy(), c.copy())))
    t0 = time.perf_counter()
    r = pp.expectation(circ, obs)
    t_pp = time.perf_counter() - t0
    allc = np.concatenate([d[3] for d in drops]) if drops else np.zeros(0)
    # |c|-weighted sample of drops, grouped by step for one forward pass
    picks = defaultdict(list)
    if len(allc):
        offsets = np.cumsum([0] + [len(d[3]) for d in drops])
        for j in rng.choice(len(allc), size=min(SAMPLES, len(allc)), p=np.abs(allc) / np.abs(allc).sum()):
            b = int(np.searchsorted(offsets, j, side="right") - 1)
            picks[drops[b][0]].append((drops[b], int(j - offsets[b])))
    sv = ql.StateVector(n, DEV, dtype=np.complex128)
    samples = []
    for i, op in enumerate(circ.ops + [None]):
        for (step, X, Z, c), k in picks.get(i, ()):
            lab = label(X[k], Z[k], n)
            samples.append({"step": step, "coeff": float(c[k]), "weight": lab.count(" ") + 1,
                            "expect": float(sv.expectation(lab))})
        if op is not None:
            sv.apply_matrix(op.matrix(), op.qubits)
    exact = float(sv.expectation(obs))
    del sv
    DEV.xp.get_default_memory_pool().free_all_blocks()
    return {"case": name, "n": n, "obs": obs, "min_coeff": min_coeff, "value": r.value, "exact": exact,
            "error": r.value - exact, "bound": r.error_bound, "l2": float(np.sqrt((allc ** 2).sum())),
            "drops": int(len(allc)), "peak_terms": r.max_terms, "seconds_pp": round(t_pp, 2), "samples": samples}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[24, 28])
    ap.add_argument("--min-coeff", type=float, nargs="+", default=[1e-2, 1e-3, 1e-4])
    ap.add_argument("--out", default=None, help="write the dataset as JSON")
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    rows = []
    print(f"{'case':<22} {'n':>3} {'min_c':>6} {'value':>9} {'error':>9} {'bound':>9} {'L2':>9} "
          f"{'drops':>8} {'E|<P>|':>8} {'IS err':>9} {'pp s':>6}")
    for name, n, circ, obs in cases(a.sizes):
        for mc in a.min_coeff:
            row = run_case(name, n, circ, obs, mc, rng)
            rows.append(row)
            mean_p = np.mean([abs(s["expect"]) for s in row["samples"]]) if row["samples"] else math.nan
            # importance-sampling check of the linear identity: -error = sum c <P> ~ L1 * mean(sign(c) <P>)
            is_err = -row["bound"] * np.mean([np.sign(s["coeff"]) * s["expect"] for s in row["samples"]]) \
                if row["samples"] else 0.0
            print(f"{name:<22} {n:>3} {mc:>6.0e} {row['value']:>9.5f} {row['error']:>9.2e} {row['bound']:>9.2e} "
                  f"{row['l2']:>9.2e} {row['drops']:>8} {mean_p:>8.3f} {is_err:>9.2e} {row['seconds_pp']:>6.1f}", flush=True)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(rows, f)
        print(f"wrote {len(rows)} rows to {a.out}")


if __name__ == "__main__":
    main()
