"""Minimise an expectation over a circuit's symbolic parameters.

BFGS with a backtracking (Armijo) line search, driven by the state vector's adjoint gradient
(`StateVector.gradient`, complex128), so each step costs about three state-vector passes
whatever the number of parameters. numpy only. Circuits wider than the state-vector limit
have no gradient here; sweep them instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .circuit import Circuit
from .device import get_device
from .jobs import checkpoint
from .pauli import PauliSum


@dataclass
class OptimizeResult:
    params: dict[str, float]  # every parameter: the optimised ones and the fixed ones
    value: float
    grad_norm: float
    iterations: int
    evaluations: int
    converged: bool
    history: list[float] = field(default_factory=list)  # best value after each iteration
    starts: list[dict] = field(default_factory=list)  # per start: start point, final value


def _bfgs(fg, x0, max_iter, gtol, ftol, history):
    x = np.asarray(x0, dtype=float)
    f, g = fg(x)
    n_eval, H = 1, np.eye(len(x))
    converged, it = False, 0
    for it in range(1, max_iter + 1):
        checkpoint(it, max_iter)
        p = -H @ g
        slope = float(g @ p)
        if slope >= 0:  # not a descent direction: restart from steepest descent
            H, p = np.eye(len(x)), -g
            slope = float(g @ p)
        a = 1.0
        for _ in range(40):
            f_new, g_new = fg(x + a * p)
            n_eval += 1
            if f_new <= f + 1e-4 * a * slope:
                break
            a *= 0.5
        else:
            converged = True  # no decrease along a descent direction: at the optimum to rounding
            break
        s, y = a * p, g_new - g
        sy = float(s @ y)
        if sy > 1e-12:
            rho, eye = 1.0 / sy, np.eye(len(x))
            H = (eye - rho * np.outer(s, y)) @ H @ (eye - rho * np.outer(y, s)) + rho * np.outer(s, s)
        df = f - f_new
        x, f, g = x + s, f_new, g_new
        history.append(float(f))
        if np.max(np.abs(g)) < gtol or df < ftol * (1 + abs(f)):
            converged = True
            break
    return x, f, g, it, n_eval, converged


def minimize(circuit: Circuit, observable, start: dict[str, float] | None = None,
             fixed: dict[str, float] | None = None, device=None, max_iter: int = 200, restarts: int = 0,
             seed: int | None = None, gtol: float = 1e-6, ftol: float = 1e-10,
             dtype=np.complex128) -> OptimizeResult:
    """Minimise <observable> over the circuit's parameters not in `fixed`, from `start` (missing
    entries start at 0.1) and from `restarts` more random starts in [0, pi). `dtype` is the
    state's precision (complex64 halves memory and is faster where FP64 is slow)."""
    from .statevector import StateVector

    obs = PauliSum.parse(observable)
    fixed = {k: float(v) for k, v in (fixed or {}).items()}
    names = [p for p in circuit.parameters if p not in fixed]
    if not names:
        raise ValueError("no free parameters: every parameter is fixed")
    unknown = sorted(set(start or {}) - set(names))
    if unknown:
        raise ValueError(f"start names {', '.join(unknown)}, which are not free parameters "
                         f"(free: {', '.join(names)})")
    dev = get_device(device)
    if circuit.num_qubits > dev.max_statevector_qubits():
        raise ValueError(f"{circuit.num_qubits} qubits is past the state-vector limit "
                         f"({dev.max_statevector_qubits()}) that gradients need")
    sv = StateVector(circuit.num_qubits, dev, dtype=dtype)

    def fg(x):
        binding = {**fixed, **dict(zip(names, map(float, x)))}
        value, grads = sv.gradient(circuit, obs, binding)
        return float(np.real(value)), np.array([grads[nm] for nm in names], dtype=float)

    rng = np.random.default_rng(seed)
    x0s = [np.array([float((start or {}).get(nm, 0.1)) for nm in names])]
    x0s += [rng.uniform(0, np.pi, len(names)) for _ in range(restarts)]
    best, total_eval, total_it, starts = None, 0, 0, []
    for x0 in x0s:
        history: list[float] = []
        x, f, g, it, n_eval, conv = _bfgs(fg, x0, max_iter, gtol, ftol, history)
        total_eval += n_eval
        total_it += it
        starts.append({"start": dict(zip(names, map(float, x0))), "value": f, "converged": conv})
        if best is None or f < best[1]:
            best = (x, f, g, conv, history)
    x, f, g, conv, history = best
    return OptimizeResult(params={**fixed, **dict(zip(names, map(float, x)))}, value=f,
                          grad_norm=float(np.max(np.abs(g))), iterations=total_it, evaluations=total_eval,
                          converged=conv, history=history, starts=starts)
