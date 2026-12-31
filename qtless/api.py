"""One entry point: say what you want measured, qtless decides how."""
from __future__ import annotations

import time
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from .circuit import Circuit, lightcone
from .device import get_device
from .jobs import Cancelled, TimedOut
from .jobs import current as current_job
from .mps import MPS
from .pauli import PauliSum
from .pauliprop import PauliPropagator
from .planner import Plan, make_plan
from .stabilizer import Stabilizer
from .statevector import StateVector
from .trajectories import run as trajectories_run

# strings at which Pauli propagation moves to the GPU: best or near it from 1k to 1.2M peak
# terms on 127-qubit kicked Ising, measured with bench/experiments/pauliprop_gpu.py
PAULIPROP_GPU_FROM = 20_000

EXACTNESS_KINDS = ("exact", "bounded", "estimated", "sampled", "stopped")


@dataclass
class Exactness:
    """How exact a result is, in a form a person or an AI partner can act on.

    kind:       exact      no approximation beyond floating-point rounding
                bounded    approximate, |error| <= bound rigorously
                estimated  approximate, error is about `estimate`, not guaranteed
                sampled    shots only: outcome frequencies carry shot noise
                stopped    a recorded run cancelled or timed out before it had a value
    bound:      rigorous absolute error bound on the expectation (None if there is none)
    estimate:   typical absolute error (None if not estimated); for `sampled`, the
                standard error of one outcome's frequency at worst, 0.5/sqrt(shots)
    confidence: probability that the bound holds: 1.0 for exact and bounded, None if unknown
    fidelity:   rigorous lower bound on |<exact|result>|^2 (MPS truncation), else 1.0
    notes:      plain-language summary
    informative: False when the bound is no tighter than the observable's own range, so it
                rules nothing out (the estimate is then the useful number)
    """
    kind: str
    bound: float | None = 0.0
    estimate: float | None = None
    confidence: float | None = 1.0
    fidelity: float = 1.0
    notes: str = ""
    informative: bool = True

    def __post_init__(self):
        if self.kind not in EXACTNESS_KINDS:
            raise ValueError(f"exactness kind must be one of {EXACTNESS_KINDS}, got {self.kind!r}")

    def as_dict(self) -> dict:
        return {"kind": self.kind, "bound": self.bound, "estimate": self.estimate,
                "confidence": self.confidence, "fidelity": self.fidelity, "notes": self.notes,
                "informative": self.informative}


@dataclass
class Result:
    plan: Plan
    expectation: float | None = None
    counts: dict[str, int] | None = None
    exactness: Exactness = field(default_factory=lambda: Exactness("exact"))
    seconds: float = 0.0
    info: dict = field(default_factory=dict)
    run_id: str | None = None  # set when the run was recorded in the experiment store

    @property
    def error_bound(self) -> float:
        """Shorthand: the bound if there is one, else the estimate, else 0."""
        e = self.exactness
        return e.bound if e.bound is not None else (e.estimate or 0.0)

    @property
    def fidelity(self) -> float:
        """Shorthand for `exactness.fidelity` (1.0 for every method but MPS)."""
        return self.exactness.fidelity

    def explain(self) -> str:
        """Plain language, for a learner or an AI partner to quote: what ran, why, what was
        ruled out, how exact the number is, and what would make it exact."""
        p, e = self.plan, self.exactness
        lines = [f"Qtless simulated {_METHOD_WORDS.get(p.method, p.method)}. It ran on {p.device}."]
        lines.append(f"Why: {p.reason}.")
        if p.alternatives:
            lines.append("Ruled out: " + "; ".join(p.alternatives) + ".")
        lines.append(f"How exact: {e.notes}.")
        if e.kind != "exact":
            lines.append(f"To make it exact: {self._exact_hint()}")
        elif self.counts is not None:
            lines.append("The expectation is already exact. The counts carry shot noise, which falls as "
                         "1/sqrt(shots).")
        else:
            lines.append("This number is already exact; nothing would change with more resources.")
        return "\n".join(lines)

    def _exact_hint(self) -> str:
        e, info = self.exactness, self.info
        if e.kind == "sampled":
            return ("ask for an observable instead of shots, which is computed exactly; "
                    "otherwise the error shrinks as 1/sqrt(shots), so 4x the shots halves it.")
        if self.plan.method == "trajectories":
            return (f"run more trajectories (now {info.get('trajectories', '?')}): the error falls as "
                    "1/sqrt(trajectories), so 4x the trajectories halves it.")
        if self.plan.method == "pauliprop":
            return (f"lower min_coeff (now {info.get('min_coeff', '?')}): every term below it is dropped, and "
                    "min_coeff=0 is exact but the number of terms can grow exponentially with depth.")
        if self.plan.method == "mps":
            return (f"raise max_bond (now {info.get('max_bond', '?')}; this run reached "
                    f"{info.get('max_bond_used', '?')}): truncation stops once the bond holds the circuit's "
                    "entanglement, which can need up to 2^(n/2).")
        return "use a method that is exact for this circuit, if one fits on the device."

    def __repr__(self) -> str:
        e = self.exactness
        parts = [f"method={self.plan.method}"]
        if self.expectation is not None:
            err = (f" ± {e.bound:.2g}" if e.bound else "") + (f" ~± {e.estimate:.2g}" if e.estimate else "")
            parts.append(f"<O>={self.expectation:.6g}{err}")
        if self.counts is not None:
            parts.append(f"{sum(self.counts.values())} shots")
        parts.append(e.kind)
        if e.fidelity < 1:
            parts.append(f"fidelity>={e.fidelity:.4f}")
        parts.append(f"{self.seconds:.3f}s")
        return "Result(" + ", ".join(parts) + ")"


def _scale(obs: PauliSum) -> float:
    """sum|c| over non-identity terms: a bound on ||O - constant||. Identity terms carry no error."""
    return float(sum(abs(c) for c, ps in obs.terms if ps))


_METHOD_WORDS = {
    "stabilizer": "the circuit with the stabilizer (Clifford) simulator, which tracks the state in polynomial memory",
    "statevector": "the full state vector, every amplitude held in memory",
    "lightcone": "only the light cones of the measured qubits: the gates that cannot affect them were dropped, "
                 "exactly",
    "mps": "the circuit as a matrix product state (MPS), which stores the state as a chain of small tensors",
    "tensornet": "the light cones of the observable as tensor networks, contracted with cuTensorNet",
    "pauliprop": "the observable with Pauli propagation, working backwards from the measurement through the "
                 "circuit",
    "trajectories": "the noisy circuit as Monte Carlo trajectories: state vectors that each take random noise "
                    "events, averaged",
}


def _exactness(method: str, *, has_obs: bool, shots: int | None, bound: float = 0.0,
               estimate: float = 0.0, fidelity: float = 1.0, scale: float = 0.0,
               dtype=np.complex64, trajectories: int = 0) -> Exactness:
    """What the run actually did, not what the plan expected. `scale` is sum|c| over the
    non-identity terms: the observable's value can only range over +-scale around its constant."""
    rounding = {"stabilizer": "no rounding (integer arithmetic)", "mps": "up to complex128 rounding",
                "pauliprop": "up to float64 rounding"}.get(method, f"up to {np.dtype(dtype).name} rounding")
    if not has_obs:
        e = Exactness("sampled", bound=None, estimate=0.5 / np.sqrt(shots), confidence=None, fidelity=fidelity,
                      notes=f"{shots} samples: each outcome frequency is within about "
                            f"{0.5 / np.sqrt(shots):.2g} of its probability (one standard error)")
        if fidelity < 1:
            e.notes += f"; drawn from an MPS state with estimated fidelity {fidelity:.4f}"
        return e
    if method == "trajectories" and estimate > 0:
        e = Exactness("estimated", bound=None, estimate=estimate, confidence=None,
                      notes=f"mean of {trajectories} trajectories (noisy state vectors); {estimate:.2g} is its standard error "
                            "(about 68% of runs land within it, 95% within twice it)")
    elif method == "pauliprop" and bound > 0:
        e = Exactness("bounded", bound=bound, estimate=estimate,
                      notes=f"Pauli propagation dropped small terms; the true value is within {bound:.2g} "
                            "(rigorous: from the dropped coefficients and the observable's range) and "
                            f"typically within {estimate:.2g} (an estimate from the dropped coefficients' L2 norm, "
                            "not guaranteed)")
    elif method == "mps" and estimate > np.finfo(dtype).eps:
        # below eps, the discarded weight is the SVD cutoff trimming rounding noise
        e = Exactness("bounded", bound=bound, estimate=estimate, fidelity=fidelity,
                      notes=f"MPS truncation: the true value is within {bound:.2g} (rigorous) and typically "
                            f"within {estimate:.2g}; fidelity is at least {fidelity:.4f}")
    else:
        why = {"stabilizer": "stabilizer tableau", "statevector": "full state vector",
               "lightcone": "light-cone slices", "mps": "MPS with no truncation",
               "tensornet": "tensor-network contraction",
               "pauliprop": "Pauli propagation with no dropped terms",
               "trajectories": "noise-free or readout-only, so one trajectory is the mean"}.get(method, method)
        e = Exactness("exact", fidelity=fidelity, notes=f"exact ({why}), {rounding}")
    if e.kind == "bounded" and scale and bound >= scale:
        e.informative = False
        e.notes += (f"; this bound is no tighter than the observable's own range (±{scale:.2g}), "
                    "so it rules nothing out")
        if e.estimate:
            e.notes += f": use the estimate (±{e.estimate:.2g}) instead"
    if shots:
        e.notes += f"; counts are {shots} samples and carry shot noise"
    return e


class RequestError(ValueError):
    """A request nothing can simulate. `code` names the mistake for the replies that carry codes (the
    MCP tools): `nothing_requested` or `observable_invalid`; the message is the one every surface shows."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def check_request(circuit: Circuit, observable, shots: int | None) -> PauliSum | None:
    """The checks every entry point makes before simulating: something is asked for, the observable
    parses and fits the circuit. Returns the observable as a PauliSum (None for shots only)."""
    if observable is None and not shots:
        raise RequestError("nothing_requested", "ask for an observable, shots, or both")
    if observable is None:
        return None
    try:
        obs = PauliSum.parse(observable)
    except ValueError as e:
        raise RequestError("observable_invalid", f"observable: {e}") from None
    if obs.max_qubit() >= circuit.num_qubits:
        raise RequestError("observable_invalid",
                           f"observable uses qubit {obs.max_qubit()} but the circuit has {circuit.num_qubits}")
    return obs


def plan_for(circuit: Circuit, obs: PauliSum | None, shots: int | None, dev, *, method: str = "auto",
             max_bond: int = 1024, dtype=np.complex64, depolarizing: float = 0.0, amplitude_damping: float = 0.0,
             readout_error: float = 0.0, trajectories: int = 200) -> Plan:
    """The plan `simulate` runs with these arguments: the planner's choice, or the method asked for,
    with noise routed to Pauli propagation (expectation values only) or to trajectories (shots, or
    amplitude damping and readout error). ValueError names a combination that cannot run."""
    routed = None  # why auto picked a noise method, for the plan's reason
    if method == "auto" and (amplitude_damping or readout_error or (depolarizing and shots)):
        method = "trajectories"  # the only noisy method that samples
    elif depolarizing and method == "auto":
        method, routed = "pauliprop", (f"depolarizing noise {depolarizing:g} requested and only expectation values: "
                                       "Pauli propagation applies the noise channel exactly per gate")
    if depolarizing and method not in ("pauliprop", "trajectories"):
        raise ValueError(f"depolarizing noise needs method 'pauliprop' or 'trajectories' (or 'auto'); "
                         f"{method} simulates the noiseless circuit")
    if method == "pauliprop" and shots:
        raise ValueError("pauliprop computes expectation values and cannot sample shots; "
                         "use method='trajectories' (or 'auto') for noisy shots")
    if method == "trajectories" and not (depolarizing or amplitude_damping or readout_error):
        raise ValueError("the trajectories method simulates noise: set depolarizing, amplitude_damping "
                         "or readout_error, or use an exact method")
    if (amplitude_damping or readout_error) and method != "trajectories":
        raise ValueError("amplitude_damping and readout_error need method='trajectories'")
    plan = make_plan(circuit, obs, shots, dev, max_bond=max_bond, dtype=dtype)
    if method == "trajectories":
        noise = ", ".join(f"{k} {v:g}" for k, v in (("depolarizing", depolarizing), ("amplitude damping",
                          amplitude_damping), ("readout error", readout_error)) if v)
        plan = Plan("trajectories", False, f"noise requested ({noise}): averaging noisy state-vector trajectories",
                    (1 << circuit.num_qubits) * np.dtype(dtype).itemsize, dev.name, {"trajectories": trajectories})
    elif method != "auto" and method != plan.method:
        plan = Plan(method, method in ("statevector", "stabilizer", "lightcone", "tensornet"), routed or "chosen by user",
                    0, dev.name)
    return plan


def simulate(circuit: Circuit, observable=None, shots: int | None = None, params: Mapping | None = None,
             device=None, method: str = "auto", max_bond: int = 1024, min_coeff: float = 1e-5,
             depolarizing: float = 0.0, seed: int | None = None, dtype=np.complex64,
             amplitude_damping: float = 0.0, readout_error: float = 0.0, trajectories: int = 200,
             max_terms: int = 5_000_000, sampled_expectation: bool = False, record=False) -> Result:
    """Expectation value of `observable` and/or `shots` samples from `circuit`.

    Noise (after every gate, on each qubit it touched): `depolarizing` alone goes to Pauli
    propagation by default; `amplitude_damping` or `readout_error` need the "trajectories"
    method, which averages `trajectories` noisy state vectors.

    `sampled_expectation=True` estimates the observable from `shots` samples per measurement
    basis, as hardware would (exactness `sampled`, with one standard error), instead of exactly.

    `record=True` (or a `qtless.store.Store`) writes the run to the experiment store and sets
    `Result.run_id`; without a `seed` one is chosen and recorded so the run can be repeated.
    A failure to record warns and never loses the result."""
    t0 = time.perf_counter()
    if record and seed is None:
        seed = int(np.random.default_rng().integers(2**31))
    call = dict(observable=observable, shots=shots, params=params, device=device, seed=seed, method=method,
                max_bond=max_bond, min_coeff=min_coeff, depolarizing=depolarizing, dtype=dtype,
                amplitude_damping=amplitude_damping, readout_error=readout_error, trajectories=trajectories)
    if max_terms != 5_000_000:  # recorded only when changed, so older runs compare cleanly
        call["max_terms"] = max_terms
    unbound = circuit
    if params:
        circuit = circuit.bind(params)
    obs = check_request(circuit, observable, shots)
    if sampled_expectation:
        if obs is None or not shots:
            raise ValueError("sampled_expectation needs both an observable and shots")
        from .sampling import estimate_from_shots

        call["sampled_expectation"] = True
        res = estimate_from_shots(circuit, obs, shots, seed=seed, device=device, method=method, max_bond=max_bond,
                                  min_coeff=min_coeff, depolarizing=depolarizing, dtype=dtype,
                                  amplitude_damping=amplitude_damping, readout_error=readout_error,
                                  trajectories=trajectories)
        res.seconds = time.perf_counter() - t0
        if record:
            res.run_id = _record(record, unbound, res, call)
        return res
    dev = get_device(device)
    plan = plan_for(circuit, obs, shots, dev, method=method, max_bond=max_bond, dtype=dtype, depolarizing=depolarizing,
                    amplitude_damping=amplitude_damping, readout_error=readout_error, trajectories=trajectories)
    res = Result(plan)
    bound, est, fid, fid_typ = 0.0, 0.0, 1.0, 1.0
    capped = None  # (max_terms, gates where the Pauli-propagation term cap dropped strings)
    n = circuit.num_qubits
    m = plan.method

    try:
        if m == "stabilizer":
            st = Stabilizer(n, seed).run(circuit)
            if obs is not None:
                res.expectation = st.expectation(obs)
            if shots:
                res.counts = st.sample(shots)
        elif m == "statevector":
            sv = StateVector(n, dev, dtype=dtype).run(circuit)
            if obs is not None:
                res.expectation = sv.expectation(obs)
            if shots:
                res.counts = sv.sample(shots, seed)
        elif m == "lightcone":
            total = 0.0
            cache: dict = {}
            for c, ps in obs.terms:
                if not ps:
                    total += c
                    continue
                sub, order = lightcone(circuit, ps)
                key = (tuple(order), tuple(sub.ops))  # same qubits can keep different gates
                if key not in cache:
                    cache[key] = StateVector(sub.num_qubits, dev, dtype=dtype).run(sub)
                remap = {q: i for i, q in enumerate(order)}
                total += c * cache[key].expectation(PauliSum([(1.0, {remap[q]: p for q, p in ps.items()})]))
                if len(cache) > 8:
                    cache.clear()
            res.expectation = total
        elif m == "mps":
            mps = MPS(n, max_bond=max_bond, device=dev).run(circuit)
            if obs is not None:
                res.expectation = mps.expectation(obs)
            if shots:
                res.counts = mps.sample(shots, seed)
            fid, fid_typ = mps.fidelity_lower_bound, mps.fidelity_estimate
            norm = _scale(obs) if obs else 0.0
            est = float(2 * np.sqrt(max(mps.discarded, 0.0)) * norm)
            # |<O>_a - <O>_b| <= ||O|| * trace distance = 2 ||O|| sqrt(1 - F) for pure states
            bound = float(min(2 * norm * np.sqrt(max(0.0, 1 - fid)), 2 * norm))
            res.info["max_bond_used"] = mps.max_bond_seen
            res.info["max_bond"] = max_bond
        elif m == "pauliprop":
            pp = PauliPropagator(n, min_coeff=min_coeff, depolarizing=depolarizing, device=dev,
                                 gpu_from=PAULIPROP_GPU_FROM, max_terms=max_terms)
            r = pp.expectation(circuit, obs)
            res.info["pauliprop_device"] = pp.ran_on
            res.expectation = r.value
            # the true value lies within the observable's range, so the error is also at most
            # sum|c| + |value - constant|: still rigorous, and finite when the drop sum is not
            const = sum(c for c, ps in obs.terms if not ps)
            bound = float(min(r.error_bound, _scale(obs) + abs(r.value - const)))
            est = min(r.error_estimate, bound)
            res.info["peak_terms"] = r.max_terms
            res.info["min_coeff"] = min_coeff
            res.info["term_cap_hit"] = bool(r.capped)
            capped = (max_terms, r.capped) if r.capped else None
            if shots:
                raise ValueError("Pauli propagation gives expectation values, not samples")
        elif m == "tensornet":
            from . import tensornet

            if shots or obs is None:
                raise ValueError("the tensornet method gives expectation values, not samples")
            limit = plan.details.get("memory_limit") or int(dev.memory_bytes * 0.8)
            res.expectation = tensornet.expectation(circuit, obs, dtype=dtype, memory_limit=limit)
            res.info.update({k: plan.details[k] for k in ("flops", "slices") if k in plan.details})
        elif m == "trajectories":
            res.expectation, est, res.counts = trajectories_run(
                circuit, obs, shots, dev, depolarizing=depolarizing, amplitude_damping=amplitude_damping,
                readout_error=readout_error, trajectories=trajectories, seed=seed, dtype=dtype)
            est = est or 0.0
            res.info["trajectories"] = trajectories
        else:
            raise ValueError(f"unknown method {m!r}")
    except Cancelled as e:
        if record:  # keep the attempt: what was asked, how far it got, and why it stopped
            job = current_job()
            done, total = job.progress if job is not None else (None, None)
            res.seconds = time.perf_counter() - t0
            res.info["stopped"] = {"reason": "timed_out" if isinstance(e, TimedOut) else "cancelled",
                                   "progress": [done, total]}
            where = f" at step {done} of {total}" if total else ""
            res.exactness = Exactness("stopped", bound=None, estimate=None, confidence=None,
                                      notes=f"{e} after {res.seconds:.0f} s{where}; no value")
            e.run_id = _record(record, unbound, res, call)
        raise
    res.exactness = _exactness(m, has_obs=obs is not None, shots=shots, bound=bound, estimate=est,
                               fidelity=fid, scale=_scale(obs) if obs else 0.0, dtype=dtype,
                               trajectories=trajectories)
    if capped:
        res.exactness.notes += (f"; the {capped[0]:,}-term cap was hit at {capped[1]} gate(s), so terms above "
                                "min_coeff were dropped too (counted in the bound and the estimate): lowering "
                                "min_coeff alone will not tighten this result")
    if m == "mps" and res.exactness.kind != "exact":
        res.exactness.notes += f"; typical fidelity ~ {fid_typ:.4f} (1 - discarded weight, not guaranteed)"
    res.seconds = time.perf_counter() - t0
    if record:
        res.run_id = _record(record, unbound, res, call)
    return res


def _record(record, circuit: Circuit, res: Result, call: dict) -> str | None:
    from .store import Store

    s = None
    try:
        s = record if isinstance(record, Store) else Store()
        return s.add_run(circuit, res, **call)
    except Exception as e:  # noqa: BLE001 - recording must never lose the result
        res.info["record_error"] = f"{type(e).__name__}: {e}"
        warnings.warn(f"run not recorded: {res.info['record_error']}", RuntimeWarning, stacklevel=3)
        return None
    finally:
        if s is not None and s is not record:
            s.close()
