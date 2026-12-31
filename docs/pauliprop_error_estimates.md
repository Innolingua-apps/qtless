# Pauli-propagation error estimates

**Recommendation:** report the L2 norm of the dropped coefficients, `sqrt(sum c_i^2)`, as the
error *estimate* next to the rigorous bound `sum |c_i|`. It covered the true error in every
non-trivial case measured (61 of 61), is a median 10x the true error (the rigorous bound is
443x), and costs nothing: the coefficients are already known when they are dropped.

## Why the error has this shape

Truncation is linear: the error of `<O>` is exactly `sum_i c_i <P_i>`, each dropped string
`P_i` evaluated on the state after the gates still ahead of it. The rigorous bound
takes `|<P_i>| = 1` and all signs aligned. In practice the `<P_i>` are small and their signs
mix, so the sum behaves like a random walk and scales with the L2 norm, not the L1 norm.

## Estimators compared

| estimator | definition | extra cost |
|---|---|---|
| bound | `sum |c_i|` (rigorous) | none |
| l2 | `sqrt(sum c_i^2)` | none |
| sweep10 | `|v(d) - v(d/10)| * 10/9` (error ~ linear in `min_coeff` d) | one run at d/10 |
| sweep3 | `|v(d) - v(d/3)| * 3/2` | one run at d/3 |
| mc | 64 dropped strings sampled by `|c|`, each `<P>` by propagation at d=1e-2; `l1 * (|mean| + 2 se)` | 64 short runs |

## Data

`bench/pauliprop_estimators.py` -> `docs/data/pauliprop_estimators.json`: 23 circuits at 24
qubits (kicked Ising 1-D and 4x6 at θ 0.3-0.9, random depth 3-5), `min_coeff` 1e-2 and 1e-3,
exact answers by complex128 state vector on the GPU. Three rows whose true error is
rounding noise (< 1e-14) are left out, which leaves 43. `bench/pauliprop_error.py`
(24 and 28 qubits, `min_coeff` down to 1e-4; its 550 KB of output is not kept in the
repository, `--out FILE` writes it) adds 18 more for l2 and bound.

Ratio = estimate / |true error|; coverage = share of cases with ratio >= 1.

| estimator | coverage | min ratio | median ratio | max ratio |
|---|---|---|---|---|
| bound | 100% (43) | 12.8 | 443 | 4281 |
| **l2** | **100% (43)** | **1.5** | **10.1** | **139** |
| l2 / 2 | 95% | 0.75 | 5.1 | 70 |
| sweep10 | 65% | 0.19 | 1.1 | 2.9 |
| 2 x sweep10 | 98% | 0.38 | 2.2 | 5.8 |
| 3 x sweep3 | 95% | 0.19 | 4.2 | 33 |
| mc | 95% | 0.00 | 8.5 | 170 |
| l2, drop-log set | 100% (18) | 3.5 | 8.5 | 429 |

Time over all 46 runs: base propagation 1.1 s, the d/10 rerun 3.2 s, the d/3 rerun 1.4 s,
Monte Carlo 4.5 s. The d/10 rerun grows with the term count, so on large cases it costs
several times the base run.

## Reading

- **l2** never missed, and its tightest margin was 1.5x (kicked 1-D, θ=0.3, where drops are
  most correlated). It is the only estimator that is both free and fully covering.
- **sweep10** is the tightest (median 1.1x) but is an unbiased guess, so it misses a third of
  the time. Doubled it covers 98% at 2.2x, the best tightness at high coverage, but it
  needs a second, more expensive run.
- **mc** is noisy: with 64 samples the mean can land near zero (min ratio 0) and it is the
  slowest. Not worth it.
- **bound** stays useful as the guarantee, but it is two to three orders of magnitude loose.

## Caveats

- L2 is a heuristic: it assumes the dropped terms do not add coherently. A circuit whose
  dropped strings all have `<P_i>` of the same sign near 1 would break it (the rigorous
  bound still holds). Label it an estimate, not a bound.
- Exact answers limit the study to 24-28 qubits. Larger cases need the exactness validation suite (`scripts/check.sh --slow`: MPS or
  the 32-qubit state vector).

## What qtless reports

- `exactness.estimate = l2` for pauliprop results, `bound` unchanged, kind stays `bounded`.
- `explain()` should quote the estimate when the bound rules nothing out.
- Optional, opt-in: `2 x sweep10` as a tighter estimate for users who will pay a second run.
