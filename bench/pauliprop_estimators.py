"""Pauli-propagation error estimators against exact answers.
Run: .venv/bin/python bench/pauliprop_estimators.py [--out FILE]

For each known-answer case (24 qubits, exact by state vector on the GPU) and min_coeff d:
  E1  l2       sqrt(sum c_i^2) over dropped c_i (random-sign model, |<P>| <= 1)
  E2  sweep10  |v(d) - v(d/10)| * 10/9   (error assumed to scale ~linearly with d)
      sweep3   |v(d) - v(d/3)| * 3/2
  E3  mc       Monte Carlo over dropped strings: sample S strings with p ~ |c|, estimate each
               <P> by propagating it through its prefix at min_coeff 1e-2; report
               |mean| + 2 standard errors, scaled by sum |c|
Coverage = fraction of cases with |true error| <= estimate; tightness = median estimate/|error|.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0])
import qtless as ql  # noqa: E402
from qtless.circuit import Circuit, decompose_to_2q  # noqa: E402
from qtless.examples import kicked_ising  # noqa: E402
from qtless.pauliprop import PauliPropagator  # noqa: E402

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from pauliprop_error import label  # noqa: E402

DEV = ql.get_device("gpu")
N = 24
MC_SAMPLES = 64
MC_INNER = 1e-2


def cases():
    mid = N // 2
    for theta in (0.3, 0.5, 0.7, 0.9):
        for steps in (4, 6):
            yield f"kicked 1D t{steps} θ={theta}", kicked_ising(1, N, steps, theta), {f"Z{mid}": 1.0}
    for theta in (0.3, 0.5):
        for steps in (3, 4, 5):
            yield f"kicked 4x6 t{steps} θ={theta}", kicked_ising(4, 6, steps, theta), {"Z15": 1.0}
    for depth in (3, 4, 5):
        for seed in range(3):
            yield (f"random d{depth} s{seed}", ql.random_circuit(N, depth, seed=100 * depth + seed),
                   {f"Z{mid} Z{mid + 1}": 1.0, f"X{mid - 1}": 0.5})


def propagate(circ, obs, d, log=None):
    pp = PauliPropagator(N, min_coeff=d, on_drop=log)
    t0 = time.perf_counter()
    r = pp.expectation(circ, obs)
    return r, time.perf_counter() - t0


def mc_estimate(circ, drops, rng):
    allc = np.concatenate([c for _, _, _, c in drops])
    l1 = np.abs(allc).sum()
    offsets = np.cumsum([0] + [len(c) for *_, c in drops])
    vals = []
    t0 = time.perf_counter()
    for j in rng.choice(len(allc), size=MC_SAMPLES, p=np.abs(allc) / l1):
        b = int(np.searchsorted(offsets, j, side="right") - 1)
        step, X, Z, c = drops[b]
        k = int(j - offsets[b])
        lab = label(X[k], Z[k], N)
        prefix = Circuit(N, list(circ.ops[:step]))
        p = PauliPropagator(N, min_coeff=MC_INNER).expectation(prefix, lab).value if lab else 1.0
        vals.append(np.sign(c[k]) * p)
    vals = np.array(vals)
    mean, se = vals.mean(), vals.std(ddof=1) / np.sqrt(len(vals))
    # -error = sum c <P> ~ l1 * mean
    return float(l1 * (abs(mean) + 2 * se)), float(-l1 * mean), time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-coeff", type=float, nargs="+", default=[1e-2, 1e-3])
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    rows = []
    print(f"{'case':<22} {'d':>6} {'|err|':>9} {'bound':>8} {'l2':>8} {'sweep10':>8} {'sweep3':>8} "
          f"{'mc':>8} {'t':>5} {'t/10':>5} {'t/3':>5} {'t mc':>5}")
    for name, circ, obs in cases():
        circ = decompose_to_2q(circ)
        sv = ql.StateVector(N, DEV, dtype=np.complex128).run(circ, fuse_gates=False)
        exact = float(sv.expectation(obs))
        del sv
        for d in a.min_coeff:
            drops = []
            r, t = propagate(circ, obs, d, lambda s, X, Z, c: drops.append((s, X.copy(), Z.copy(), c.copy())))
            r10, t10 = propagate(circ, obs, d / 10)
            r3, t3 = propagate(circ, obs, d / 3)
            allc = np.concatenate([c for *_, c in drops]) if drops else np.zeros(0)
            mc, mc_signed, tmc = mc_estimate(circ, drops, rng) if drops else (0.0, 0.0, 0.0)
            row = {"case": name, "min_coeff": d, "value": r.value, "exact": exact, "error": r.value - exact,
                   "bound": r.error_bound, "l2": float(np.sqrt((allc ** 2).sum())),
                   "sweep10": abs(r.value - r10.value) * 10 / 9, "sweep3": abs(r.value - r3.value) * 3 / 2,
                   "mc": mc, "mc_signed": mc_signed, "t": t, "t10": t10, "t3": t3, "tmc": tmc}
            rows.append(row)
            print(f"{name:<22} {d:>6.0e} {abs(row['error']):>9.2e} {row['bound']:>8.1e} {row['l2']:>8.1e} "
                  f"{row['sweep10']:>8.1e} {row['sweep3']:>8.1e} {row['mc']:>8.1e} {t:>5.1f} {t10:>5.1f} "
                  f"{t3:>5.1f} {tmc:>5.1f}", flush=True)
    print("\nestimator  coverage  median est/|err|  (|err| > 1e-6 only for the ratio)")
    for key in ("bound", "l2", "sweep10", "sweep3", "mc"):
        cov = np.mean([abs(r["error"]) <= r[key] for r in rows])
        ratio = np.median([r[key] / abs(r["error"]) for r in rows if abs(r["error"]) > 1e-6])
        print(f"{key:<10} {cov:>8.0%} {ratio:>17.1f}")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(rows, f)
        print(f"wrote {len(rows)} rows to {a.out}")


if __name__ == "__main__":
    main()
