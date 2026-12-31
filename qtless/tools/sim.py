"""The simulation tools: info, circuit_validate, circuit_describe, plan, run, sweep, optimize, baseline."""
from __future__ import annotations

import functools
from typing import Annotated, Any

import numpy as np
from mcp.server.mcpserver import Context
from pydantic import Field

from .. import __version__, families, fmt, jobs
from .. import sweep as sweeps  # the module; `sweep` here is the tool
from ..api import RequestError, check_request, simulate
from ..circuit import Circuit
from ..device import get_device
from ..pauli import PauliSum
from ..planner import budget_text, make_plan
from ..stabilizer import is_clifford
from ..store import Store
from .circuits import MAX_DIAGRAM_OPS, MAX_DIAGRAM_QUBITS, CircuitError, diagram, load_circuit
from .core import Fail, _user_errors, registry
from .jobs_async import DEFAULT_TIMEOUT_S, _job

# parameter descriptions, shared by the tools
CircuitArg = Annotated[str | dict[str, Any], Field(
    description="OpenQASM 2 or 3 text, or JSON {num_qubits, ops: [{gate, qubits, params}]}; gate names as in "
                "qelib1 (h, x, cx, rz, rzz, ...). Parameters may be symbols (theta) bound through params. "
                "For large circuits do not write gates out: give {\"path\": \"file.qasm\"} (or .json), "
                "a recipe {\"recipe\": {...}, \"graph\": {\"n\", \"edges\", \"weights\"?} or {\"suite\": name, "
                "\"instance\": k}, \"p\": layers} "
                "(recipe_help shows the grammar), or a family: " + "; ".join(f"{{\"family\": \"{k}\", ...}} with {v[1]}"
                                            for k, v in families.FAMILIES.items()) + ".")]
ObservableArg = Annotated[str | dict[str, Any] | None, Field(
    description="Pauli sum, qubit index after each letter: 'Z0 Z1 + 0.5 X2', '-1.0 Y3'; or a problem spec "
                "{\"maxcut\": edges}, {\"ising\": {edges, J, h}}, {\"magnetization\": n}; or a stored one "
                "{\"problem\": name} (with the call's project, or {\"problem\": name, \"project\": p}). "
                "Omit for samples only.")]
ShotsArg = Annotated[int | None, Field(
    description="Number of measurement samples of all qubits; counts come back as bitstrings with qubit 0 leftmost "
                "(the reverse of Qiskit).")]
ParamsArg = Annotated[dict[str, float] | None, Field(
    description="Values for the circuit's symbolic parameters, e.g. {\"gamma\": 0.4}.")]
DeviceArg = Annotated[str | None, Field(description="'gpu', 'cpu' or omitted for the default (see info).")]
MaxBondArg = Annotated[int, Field(description="MPS bond dimension cap; higher is more exact and slower.")]
RecordArg = Annotated[bool, Field(
    description="Store the run in the experiment store and return run_id, for notes, threads and comparisons.")]
ProjectArg = Annotated[str | None, Field(
    description="Add the run to this project (implies record=true); an unknown project is created with no goal.")]
TimeoutArg = Annotated[float, Field(description="Stop the simulation after this many seconds (error timed_out).")]


def _backends(dev) -> dict:
    from ..statevector import default_engine

    out = {
        "stabilizer": "Clifford circuits, any width, exact",
        "statevector": f"exact up to {dev.max_statevector_qubits(np.complex64)} qubits at complex64 "
                       f"(engine {default_engine(dev, 20)})",
        "lightcone": "exact expectation values when each term's backward light cone fits a state vector",
        "mps": "exact when the entanglement bound fits max_bond, otherwise truncated with a fidelity bound",
        "pauliprop": "expectation values of wide circuits with a rigorous bound and an L2 estimate"
                     + (" (moves to the GPU past 20,000 strings)" if dev.is_gpu else ""),
        "trajectories": "noisy circuits (depolarizing, amplitude damping, readout error) by Monte Carlo",
    }
    if dev.is_gpu:
        from .. import tensornet

        if tensornet.usable():
            out["tensornet"] = "exact expectation values of wide cones by cuTensorNet contraction, sliced to the budget"
    return out


@registry.tool(description="qtless version, the device it simulates on, its memory budget and where that "
                         "budget came from, and the simulation methods available here. Use first, to know how "
                         "large a circuit fits before planning runs.")
def info() -> dict:
    dev = get_device("auto")
    return {
        "qtless": __version__,
        "device": {"name": dev.name, "is_gpu": dev.is_gpu, "unified_memory": dev.unified,
                   "memory_bytes": dev.memory_bytes},
        "budget": budget_text(dev),
        "backends": _backends(dev),
    }


METHODS = ("auto", "statevector", "stabilizer", "lightcone", "mps", "tensornet", "pauliprop", "trajectories")
EXPECTATION_ONLY = ("lightcone", "tensornet", "pauliprop")


def _obs(observable, project: str | None = None) -> str | None:
    """Resolve an observable argument (Pauli text, problem spec, or stored problem name) to Pauli text."""
    if not isinstance(observable, dict):
        return observable
    from .. import problems

    try:
        if "problem" in observable:
            proj = observable.get("project") or project
            if not proj:
                raise Fail("observable_invalid", "{\"problem\": name} needs a project",
                           "pass project=... on the call, or {\"problem\": name, \"project\": p}")
            with Store() as s:
                try:
                    found = {x["name"]: x["spec"] for x in s.problems(proj)}
                except ValueError as e:
                    raise Fail("observable_invalid", str(e), "project_list shows the projects") from None
            if observable["problem"] not in found:
                raise Fail("observable_invalid", f"project {proj!r} has no problem {observable['problem']!r}; "
                           f"it has: {', '.join(found) or 'none'}", "define one with problem_define")
            observable = found[observable["problem"]]
        return problems.to_text(problems.observable(observable))
    except ValueError as e:
        raise Fail("observable_invalid", str(e), "see the observable argument for the accepted forms") from None


def _request(c: Circuit, observable: str | None, shots: int | None, params: dict | None,
             method: str = "auto", depolarizing: float = 0.0) -> PauliSum | None:
    """Check a plan/run request before simulating, so each mistake gets its own code."""
    try:
        obs = check_request(c, observable, shots or None)
    except RequestError as e:
        next_step = {"nothing_requested": "give observable (a Pauli sum such as 'Z0 Z1 + 0.5 X2') and/or shots",
                     "observable_invalid": f"write a Pauli sum such as 'Z0 Z1 + 0.5 X2' on qubits 0..{c.num_qubits - 1}"}
        raise Fail(e.code, str(e), next_step[e.code]) from None
    missing = [p for p in c.parameters if p not in (params or {})]
    if missing:
        raise Fail("params_missing", f"no value for the circuit's parameter(s) {', '.join(missing)}",
                   "pass params={" + ", ".join(f'"{p}": value' for p in missing) + "}")
    if method not in METHODS:
        raise Fail("method_unknown", f"unknown method {method!r}",
                   f"use method='auto' (qtless picks) or one of {', '.join(METHODS[1:])}")
    if method in EXPECTATION_ONLY and (shots or obs is None):
        raise Fail("method_unsuitable", f"{method} computes expectation values; it cannot draw shots",
                   "drop shots and give an observable, or use method='auto'; plan shows suitable methods")
    if method == "trajectories" and not depolarizing:
        raise Fail("method_unsuitable", "trajectories simulate noise, and none was requested",
                   "set depolarizing > 0, or use method='auto' for an exact noiseless run; plan shows suitable methods")
    return obs


@registry.tool(description="Check a circuit (OpenQASM 2/3 text, or JSON {num_qubits, ops: [{gate, qubits, params}]}) "
                         "without running it. Use after writing or editing a circuit, before plan or run. Returns "
                         "valid, and errors with the QASM line or JSON op index.")
def circuit_validate(circuit: CircuitArg) -> dict:
    try:
        c = load_circuit(circuit)
    except CircuitError as e:
        return {"valid": False, "errors": [{"message": str(e), **e.where}], "num_qubits": None, "num_ops": None}
    return {"valid": True, "errors": [], "num_qubits": c.num_qubits, "num_ops": len(c.ops)}


@registry.tool(description="Summarise a circuit: qubits, gate counts, depth, two-qubit gate count, whether it is "
                         "Clifford (then any width simulates exactly), symbolic parameters, and a text diagram "
                         f"when it has at most {MAX_DIAGRAM_QUBITS} qubits and {MAX_DIAGRAM_OPS} gates. Use to "
                         "check a circuit is what was meant, or to list the parameters a sweep can vary.")
@_user_errors
def circuit_describe(circuit: CircuitArg) -> dict:
    c = load_circuit(circuit)
    small = c.num_qubits <= MAX_DIAGRAM_QUBITS and len(c.ops) <= MAX_DIAGRAM_OPS
    return {"num_qubits": c.num_qubits, "num_ops": len(c.ops), "depth": c.depth(), "gates": c.counts(),
            "two_qubit_gates": sum(len(o.qubits) >= 2 for o in c.ops),
            "clifford": (not c.parameters) and is_clifford(c), "parameters": c.parameters,
            "diagram": diagram(c) if small else None}


@registry.tool(description="Choose how a circuit would be simulated, without running it: the method, whether it "
                         "is exact, memory needed against the device budget, and why the other methods were not "
                         "chosen. Give an observable (Pauli sum such as 'Z0 Z1 + 0.5 X2') and/or shots. Use before "
                         "a run that may be large (about 30+ qubits), or to explain why a method suits a circuit. "
                         "exact=false means run's value will carry a bound or an estimate, not an exact number.")
@_user_errors
def plan(circuit: CircuitArg, observable: ObservableArg = None, shots: ShotsArg = None,
         params: ParamsArg = None, device: DeviceArg = None, max_bond: MaxBondArg = 1024) -> dict:
    observable = _obs(observable)
    c = load_circuit(circuit)
    obs = _request(c, observable, shots, params)
    c = c.bind(params) if c.parameters else c
    dev = get_device(device)
    p = make_plan(c, obs, shots or None, dev, max_bond=max_bond)
    return {"method": p.method, "exact": p.exact, "memory_bytes": p.memory_bytes, "device": p.device,
            "budget": p.budget, "reason": p.reason, "alternatives": p.alternatives,
            "details": {k: str(v) for k, v in p.details.items()}, "explanation": p.explain()}


@registry.tool(description="Simulate a circuit: the expectation of an observable (Pauli sum) and/or shots samples. "
                         "Returns the value with its exactness (exact, bounded with a rigorous bound, estimated, "
                         "or sampled), the method used, seconds, counts (top 64), and run_id when record=true "
                         "stores the run. method: auto (default), statevector, stabilizer, lightcone, mps, "
                         "tensornet, pauliprop or trajectories. One simulation runs at a time; long runs report "
                         "progress, can be cancelled, and stop after timeout_s seconds. Quote the value with its "
                         "exactness: a 'bounded' value v with bound b means the true value is in [v-b, v+b]; "
                         "'estimated' errors are typical, not guaranteed (check by tightening max_bond or "
                         "min_coeff and running again). Pass the whole circuit, never a hand-trimmed one: the "
                         "planner already cuts each term to its light cone, exactly.")
@_user_errors
async def run(circuit: CircuitArg, observable: ObservableArg = None, shots: ShotsArg = None,
              params: ParamsArg = None,
              method: Annotated[str, Field(description="auto picks per circuit; name a method only to test or "
                                                       "compare one.")] = "auto",
              device: DeviceArg = None, max_bond: MaxBondArg = 1024,
              min_coeff: Annotated[float, Field(description="Pauli propagation drops terms below this coefficient; "
                                                            "lower is more exact and slower.")] = 1e-5,
              depolarizing: Annotated[float, Field(description="Depolarizing probability after each gate (noise "
                                                               "model: Pauli propagation for an observable, "
                                                               "trajectories for shots); 0 is noiseless.")] = 0.0,
              seed: Annotated[int | None, Field(description="Random seed for shots and trajectories.")] = None,
              sampled_expectation: Annotated[bool, Field(
                  description="Estimate the observable from shots as hardware would: each group of commuting "
                              "terms measured in its own rotated basis with `shots` samples; the value comes "
                              "with one standard error (exactness 'sampled'). Needs observable and shots.")] = False,
              record: RecordArg = False, project: ProjectArg = None,
              timeout_s: TimeoutArg = DEFAULT_TIMEOUT_S, ctx: Context | None = None) -> dict:
    record = record or bool(project)
    observable = _obs(observable, project)
    c = load_circuit(circuit)
    _request(c, observable, shots, params, method, depolarizing)
    try:
        r = await _job(ctx, lambda: simulate(
            c, observable, shots=shots or None, params=params or None, device=device, method=method,
            max_bond=max_bond, min_coeff=min_coeff, depolarizing=depolarizing, seed=seed,
            sampled_expectation=sampled_expectation, record=record), timeout_s)
    except jobs.Cancelled as e:  # a stopped recorded run belongs to the project too
        _join(project, getattr(e, "run_id", None), {})
        raise
    out = {"expectation": r.expectation, "exactness": r.exactness.as_dict(), "method": r.plan.method,
           "seconds": r.seconds, "run_id": r.run_id, "explain": r.explain(),
           "info": {k: v for k, v in r.info.items() if isinstance(v, (int, float, str, bool, type(None)))}}
    if r.counts is not None:
        out.update(fmt.counts(r.counts))
    _join(project, r.run_id, out)
    return out


MAX_SWEEP_POINTS = 10_000
SWEEP_FULL_POINTS = 400  # values listed in the reply up to this many points under detail='auto'
SWEEP_LOWEST = 10


@registry.tool(description="Sweep one or two symbolic parameters over a grid and return the expectation at every "
                         "point: axes=[{param, start, stop, points}] (one or two), other parameters fixed by params. "
                         "Runs as one batched state-vector pass when it fits (exact), else point by point. Returns "
                         "the axis values, the min and max with their parameters, the lowest points, and values (a "
                         f"list, or rows over the first axis) up to {SWEEP_FULL_POINTS} points unless detail='full'; "
                         f"record=true stores the whole sweep as one run. At most {MAX_SWEEP_POINTS} points. Runs as one "
                         "job: serialised with run, with progress, cancellation and timeout_s. Use for an energy "
                         "landscape or to find good starting angles; prefer it to many single runs.")
@_user_errors
async def sweep(circuit: CircuitArg,
                observable: Annotated[str | dict[str, Any], Field(description="Pauli sum (or problem spec) to evaluate at every point, "
                                                             "e.g. 'Z0 Z1 + Z1 Z2'.")],
                axes: Annotated[list[dict[str, Any]], Field(
                    description="One or two axes, each {param, start, stop, points}; points per axis, inclusive "
                                "of start and stop.")],
                params: Annotated[dict[str, float] | None, Field(
                    description="Fixed values for the parameters not swept.")] = None,
                device: DeviceArg = None,
                detail: Annotated[str, Field(
                    description=f"'auto' (values listed up to {SWEEP_FULL_POINTS} points, else a summary), "
                                "'summary' or 'full'.")] = "auto",
                record: Annotated[bool, Field(
                    description="Store the sweep as one run (values saved with it) and return its run_id.")] = False,
                project: ProjectArg = None, timeout_s: TimeoutArg = DEFAULT_TIMEOUT_S,
                ctx: Context | None = None) -> dict:
    import time

    record = record or bool(project)
    observable = _obs(observable, project)

    t0 = time.perf_counter()
    c = load_circuit(circuit)
    obs = _request(c, observable, None, {p: 0.0 for p in c.parameters})
    bad = functools.partial(Fail, "sweep_invalid",
                            suggestion="sweep one or two symbolic parameters of the circuit (circuit_describe lists "
                                       "them) with axes=[{param, start, stop, points}], fixing the rest in params")
    if not 1 <= len(axes) <= 2:
        raise bad("give one or two axes: [{param, start, stop, points}]")
    names = [str(a.get("param")) for a in axes]
    for nm in names:
        if nm not in c.parameters:
            raise bad(f"{nm!r} is not a parameter of this circuit (it has: {', '.join(c.parameters) or 'none'})")
    if len(set(names)) != len(names):
        raise bad("the two axes must sweep different parameters")
    fixed = {k: float(v) for k, v in (params or {}).items() if k not in names}
    missing = [p for p in c.parameters if p not in names and p not in fixed]
    if missing:
        raise bad(f"give fixed values for {', '.join(missing)} in params")
    grids = []
    for a in axes:
        k = int(a.get("points", 0))
        if k < 2:
            raise bad("each axis needs at least 2 points")
        grids.append(np.linspace(float(a.get("start", 0.0)), float(a.get("stop", np.pi)), k))
    shape = tuple(len(g) for g in grids)
    total = int(np.prod(shape))
    if total > MAX_SWEEP_POINTS:
        raise bad(f"{total} points requested; at most {MAX_SWEEP_POINTS} (fewer points per axis)")
    if detail not in ("auto", "summary", "full"):
        raise bad(f"detail must be 'auto', 'summary' or 'full', got {detail!r}")
    mesh = [m.ravel() for m in np.meshgrid(*grids, indexing="ij")]
    dev = get_device(device)
    ys, exactness, how = await _job(ctx, lambda: sweeps.points(c, obs, names, mesh, fixed, dev), timeout_s)
    values = ys.reshape(shape)

    def at(i):
        return sweeps.point(names, mesh, ys, i)

    out = {"axes": [{"param": nm, "values": [_g(v) for v in g]} for nm, g in zip(names, grids)],
           "min": at(int(np.argmin(ys))), "max": at(int(np.argmax(ys))),
           "lowest": [at(int(i)) for i in np.argsort(ys, kind="stable")[:SWEEP_LOWEST]],
           "exactness": exactness.as_dict(), "fixed": fixed, "how": how, "seconds": time.perf_counter() - t0}
    if detail == "full" or (detail == "auto" and total <= SWEEP_FULL_POINTS):
        out["values"] = np.vectorize(_g, otypes=[float])(values).tolist()
    else:
        out["values"] = None
        out["values_note"] = (f"{total} values not listed (detail='full' lists them"
                              + ("; they are saved with the recorded run)" if record else ")"))
    if record:
        out["run_id"] = sweeps.record(c, observable, names, grids, values, fixed, dev, exactness, how,
                                      out["min"], out["max"], time.perf_counter() - t0)
        _join(project, out["run_id"], out)
    return out


_g = sweeps.g  # 7 significant digits, as the sweep reports values


@registry.tool(description="Find the parameters that minimise an expectation (maximise: negate the observable), by "
                         "BFGS on exact adjoint gradients (float64 state vector; up to the state-vector limit). "
                         "Starts from start (missing parameters at 0.1) plus `restarts` random starts. Returns the "
                         "best parameters, the value there with its exactness, iterations, whether it converged, "
                         "the value history and each start's result; record=true stores the run at the optimum. "
                         "Use after a coarse sweep, or to go to more QAOA/VQE layers: one call replaces many "
                         "sweeps. A gradient method finds a local minimum; restarts test whether it is global.")
@_user_errors
async def optimize(circuit: CircuitArg,
                   observable: Annotated[str | dict[str, Any], Field(
                       description="Pauli sum to minimise, e.g. 'Z0 Z1 + Z1 Z2', or a problem spec / {\"problem\": name}.")],
                   start: Annotated[dict[str, float] | None, Field(
                       description="Starting values of the free parameters, e.g. from a sweep's min.")] = None,
                   params: Annotated[dict[str, float] | None, Field(
                       description="Parameters held fixed (not optimised).")] = None,
                   restarts: Annotated[int, Field(description="Extra random starts in [0, pi).")] = 0,
                   max_iter: Annotated[int, Field(description="BFGS iterations per start.")] = 200,
                   seed: Annotated[int | None, Field(description="Seed for the random starts.")] = None,
                   device: DeviceArg = None, record: RecordArg = False, project: ProjectArg = None,
                   timeout_s: TimeoutArg = DEFAULT_TIMEOUT_S, ctx: Context | None = None) -> dict:
    from ..optimize import minimize

    record = record or bool(project)
    observable = _obs(observable, project)

    c = load_circuit(circuit)
    _request(c, observable, None, {p: 0.0 for p in c.parameters})
    if not c.parameters:
        raise Fail("invalid_request", "the circuit has no symbolic parameters to optimise",
                   "use symbols as gate angles (rz(theta) q[0];) or a family such as qaoa_maxcut")
    if not 0 <= restarts <= 100 or not 1 <= max_iter <= 10_000:
        raise Fail("invalid_request", "restarts must be 0-100 and max_iter 1-10000", "lower restarts or max_iter")
    dev = get_device(device)
    if c.num_qubits > dev.max_statevector_qubits():
        raise Fail("method_unsuitable",
                   f"{c.num_qubits} qubits is past the state-vector limit ({dev.max_statevector_qubits()}) that "
                   "gradients need", "sweep the parameters instead (sweep runs point by point with any method)")

    def work():
        r = minimize(c, observable, start=start, fixed=params, device=dev, max_iter=max_iter, restarts=restarts,
                     seed=seed)
        return r, simulate(c, observable, params=r.params, device=dev, record=record)

    r, final = await _job(ctx, work, timeout_s)
    if final.run_id and r.history:  # the full history, for the chat page's plot
        with Store() as s:
            s.save_array(final.run_id, "optimizer_history", np.asarray(r.history))
    hist = r.history if len(r.history) <= 50 else r.history[:: max(1, len(r.history) // 50)] + r.history[-1:]
    out = {"params": {k: _g(v) for k, v in r.params.items()}, "value": r.value,
            "expectation": final.expectation, "exactness": final.exactness.as_dict(), "method": final.plan.method,
            "converged": r.converged, "grad_norm": r.grad_norm, "iterations": r.iterations,
            "evaluations": r.evaluations, "history": [_g(v) for v in hist],
            "starts": [{"start": {k: _g(v) for k, v in st["start"].items()}, "value": _g(st["value"]),
                        "converged": st["converged"]} for st in r.starts],
            "run_id": final.run_id}
    _join(project, final.run_id, out)
    return out


@registry.tool(description="Exact classical reference values, so approximation ratios come from a tool. "
                         "problem='maxcut' with edges: the maximum cut (exhaustive to 26 nodes, branch and bound to "
                         "40; a dense graph may stop at the time limit with proven bounds, optimal=false). "
                         "problem='ground_energy' with observable: the lowest eigenvalue by Lanczos (to about the "
                         "state-vector limit), with its residual as the error. With run_id (a stored run of the "
                         "same cost Z_a Z_b sum, or of the same observable) the reply also gives that run's "
                         "expected cut and approximation ratio, or its energy above the ground state.")
@_user_errors
async def baseline(problem: Annotated[str, Field(description="'maxcut' or 'ground_energy'.")],
                   edges: Annotated[list[list[float]] | None, Field(
                       description="maxcut: edges [a, b] or [a, b, weight], nodes from 0.")] = None,
                   observable: Annotated[str | dict[str, Any] | None, Field(
                       description="ground_energy: the Hamiltonian as a Pauli sum, e.g. '-1 Z0 Z1 - 0.5 X0', "
                                   "or a problem spec / {\"problem\": name, \"project\": p}.")] = None,
                   num_qubits: Annotated[int | None, Field(
                       description="ground_energy: qubits, if more than the observable touches.")] = None,
                   run_id: Annotated[str | None, Field(
                       description="A stored run to rate against the reference.")] = None,
                   device: DeviceArg = None, timeout_s: TimeoutArg = DEFAULT_TIMEOUT_S,
                   ctx: Context | None = None) -> dict:
    from .. import baselines

    observable = _obs(observable)

    run = None
    if run_id:
        with Store() as s:
            row = s.get_run(run_id)
            run = {"observable": PauliSum.from_json(row["observable"]),
                   "expectation": s.runs(run_id=run_id)[0]["expectation"]}
        if run["observable"] is None or run["expectation"] is None:
            raise Fail("invalid_request", f"run {run_id} has no expectation value to rate",
                       "pass a run of the cost observable")
    if problem == "maxcut":
        if not edges:
            raise Fail("invalid_request", "maxcut needs edges", "pass edges as [[a, b], ...]")
        try:
            r = await _job(ctx, lambda: baselines.maxcut(edges, time_limit=max(1.0, timeout_s - 5)), timeout_s)
        except ValueError as e:
            raise Fail("too_large", str(e), "use a sparser or smaller graph")
        out = {"problem": "maxcut", "max_cut": r.value, "upper_bound": r.upper_bound, "optimal": r.optimal,
               "assignment": r.assignment, "method": r.method, "seconds": round(r.seconds, 2), "notes": r.notes}
        if run:
            cost = PauliSum.parse(" + ".join(f"{e[2] if len(e) > 2 else 1} Z{int(e[0])} Z{int(e[1])}"
                                             for e in edges))
            if _pauli_dict(run["observable"]) != _pauli_dict(cost):
                raise Fail("invalid_request", f"run {run_id} measured something other than the cost "
                           "sum of w Z_a Z_b over these edges", "rate a run of the cost observable")
            total = sum(float(e[2]) if len(e) > 2 else 1.0 for e in edges)
            cut = (total - run["expectation"]) / 2
            out.update({"run_id": run_id, "expected_cut": _g(cut), "approximation_ratio": _g(cut / r.value)})
        return out
    if problem == "ground_energy":
        if not observable:
            raise Fail("invalid_request", "ground_energy needs an observable", "pass the Hamiltonian as a Pauli sum")
        try:
            obs = PauliSum.parse(observable)
        except ValueError as e:
            raise Fail("observable_invalid", str(e), "write it like '-1 Z0 Z1 - 0.5 X0'")
        try:
            r = await _job(ctx, lambda: baselines.ground_energy(obs, num_qubits, device=device), timeout_s)
        except ValueError as e:
            raise Fail("too_large", str(e), "use fewer qubits")
        out = {"problem": "ground_energy", "energy": r.energy, "residual": r.residual, "converged": r.converged,
               "num_qubits": r.num_qubits, "applications": r.applications, "device": r.device, "notes": r.notes}
        if run:
            if _pauli_dict(run["observable"]) != _pauli_dict(obs):
                raise Fail("invalid_request", f"run {run_id} measured a different observable",
                           "rate a run of the same observable")
            gap = run["expectation"] - r.energy
            out.update({"run_id": run_id, "run_energy": run["expectation"], "above_ground": _g(gap),
                        "relative_error": _g(gap / abs(r.energy)) if r.energy else None})
        return out
    raise Fail("invalid_request", f"unknown problem {problem!r}", "use 'maxcut' or 'ground_energy'")


def _pauli_dict(p: PauliSum) -> dict:
    out: dict = {}
    for c, ps in p.terms:
        key = tuple(sorted(ps.items()))
        out[key] = round(out.get(key, 0.0) + c, 12)
    return {k: v for k, v in out.items() if v}


def _join(project: str | None, run_id: str | None, out: dict):
    """Add a recorded run to `project`, creating the project (no goal) if it is new."""
    if not project or not run_id:
        return
    with Store() as s:
        created = s.ensure_project(project)
        s.add_to_project(project, run_id)
    out["project"] = project
    out["project_created"] = created
    if created:
        out["project_note"] = f"project {project!r} did not exist and was created with an empty goal"
