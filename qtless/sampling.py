"""Compute expectation values from sampling counts."""
from __future__ import annotations

import numpy as np

from .api import Exactness
from .pauli import PauliSum


def expectation_from_counts(counts: dict[str, int], obs) -> tuple[float, Exactness]:
    """Compute expectation value and standard error from sampling counts.

    Args:
        counts: Dictionary mapping bitstrings to shot counts
        obs: Observable specification (parsed by PauliSum.parse)

    Returns:
        Tuple of (expectation_value, Exactness object with estimate and notes)

    Raises:
        ValueError: If any term has 'X' or 'Y' factors, counts is empty/total 0,
                   or a term's qubit index >= bitstring length
    """
    # Parse the observable
    obs = PauliSum.parse(obs)

    # Check for X or Y factors in any term
    for _coeff, term in obs.terms:
        for qubit, pauli in term.items():
            if pauli in ('X', 'Y'):
                raise ValueError(f"Observable contains non-diagonal term: {pauli}{qubit}")

    # Handle empty counts or zero total
    if not counts:
        raise ValueError("Empty counts dictionary")

    total = sum(counts.values())
    if total == 0:
        raise ValueError("Total count is zero")

    # Get bitstring length and validate qubit indices
    n = len(next(iter(counts)))  # Get length from first bitstring

    # Validate all terms have valid qubit indices
    for _coeff, term in obs.terms:
        for qubit in term:
            if qubit >= n:
                raise ValueError(f"Qubit index {qubit} >= bitstring length {n}")

    bitstrings = list(counts)
    weights = np.array(list(counts.values()), dtype=float)
    bits = np.array([[int(c) for c in bs] for bs in bitstrings], dtype=int)

    # s_total[k] = sum over terms of coeff * prod_Z (-1)^bit, per distinct bitstring
    s_total = np.zeros(len(bitstrings))
    for coeff, term in obs.terms:
        s = np.full(len(bitstrings), coeff)
        for qubit in term:
            s = s * (1 - 2 * bits[:, qubit])
        s_total = s_total + s

    N = weights.sum()
    value = np.sum(weights * s_total) / N
    if N <= 1:
        se = 0.0
    else:
        se = np.sqrt(np.sum(weights * (s_total - value) ** 2) / (N - 1) / N)

    return (
        float(value),
        Exactness(
            kind="sampled",
            bound=None,
            estimate=float(se),
            confidence=None,
            notes=f"{int(N)} shots; estimate is one standard error of the mean",
        ),
    )


def measurement_bases(obs) -> list[tuple[dict[int, str], list]]:
    """Group the non-constant terms of `obs` into qubit-wise commuting sets (greedy, largest
    |coeff| first): each set is measured in one basis, so it costs one batch of shots."""
    obs = PauliSum.parse(obs)
    groups: list[tuple[dict[int, str], list]] = []
    for c, ps in sorted((t for t in obs.terms if t[1]), key=lambda t: -abs(t[0])):
        for basis, terms in groups:
            if all(basis.get(q, p) == p for q, p in ps.items()):
                basis.update(ps)
                terms.append((c, ps))
                break
        else:
            groups.append((dict(ps), [(c, ps)]))
    return groups


def estimate_from_shots(circuit, obs, shots: int, *, seed: int | None = None, **simulate_kw):
    """<obs> estimated as on hardware: each qubit-wise commuting group of terms is
    measured in its own rotated basis with `shots` samples, and the value comes with one
    standard error (groups are independent, so their variances add). Returns a Result."""
    from .api import Result, simulate

    obs = PauliSum.parse(obs)
    const = sum(c for c, ps in obs.terms if not ps)
    value, var, plan, bases, seconds = const, 0.0, None, [], 0.0
    rng = np.random.default_rng(seed)
    for basis, terms in measurement_bases(obs):
        c = circuit.copy()
        for q, p in sorted(basis.items()):
            if p == "X":
                c.append("h", [q])
            elif p == "Y":
                c.append("sdg", [q])
                c.append("h", [q])
        r = simulate(c, shots=shots, seed=int(rng.integers(2**31)), **simulate_kw)
        z_obs = PauliSum([(coef, {q: "Z" for q in ps}) for coef, ps in terms])
        v, e = expectation_from_counts(r.counts, z_obs)
        value += v
        var += e.estimate ** 2
        plan = plan or r.plan
        seconds += r.seconds
        bases.append("".join(f"{p}{q}" for q, p in sorted(basis.items())))
    se = float(np.sqrt(var))
    groups = len(bases)
    res = Result(plan, expectation=float(value), seconds=seconds,
                 exactness=Exactness("sampled", bound=None, estimate=se, confidence=None,
                                     notes=f"estimated from {shots} shots in each of {groups} measurement "
                                           f"basis(es) ({groups * shots} shots in all); {se:.2g} is one standard "
                                           "error (about 68% of repeats land within it, 95% within twice it)"))
    res.info.update({"bases": bases, "shots_per_basis": shots, "total_shots": groups * shots})
    return res
