"""A parameter sweep: the expectation of an observable at every point of a grid over one or two of
the circuit's parameters, and how a sweep is recorded as one run. One batched state-vector pass when
the grid fits the device (exact up to complex64 rounding), else point by point through `simulate`,
keeping the worst point's exactness. The MCP `sweep` tool and the web /api/sweep both run on it."""
from __future__ import annotations

import numpy as np

from . import jobs
from .api import Exactness, Result, simulate
from .circuit import Circuit
from .pauli import PauliSum
from .planner import make_plan
from .statevector import StateVector
from .store import Store

RANK = {"exact": 0, "bounded": 1, "estimated": 2, "sampled": 3}  # worse to the right


def g(x) -> float:
    """7 significant digits: sweep values are complex64 at best, and shorter replies fit the client."""
    return float(f"{float(x):.7g}")


def point(names: list[str], mesh: list[np.ndarray], ys: np.ndarray, i: int) -> dict:
    """Point `i` of a sweep as {params, value}: the shape of a sweep's min, max and lowest points."""
    return {"params": {nm: g(m[i]) for nm, m in zip(names, mesh)}, "value": g(ys[i])}


def points(c: Circuit, obs: PauliSum, names: list[str], mesh: list[np.ndarray], fixed: dict,
           dev) -> tuple[np.ndarray, Exactness, str]:
    """The expectation at every point. `mesh` holds one flat array per swept parameter in `names` (the
    grid raveled), `fixed` the other parameters' values. Returns the values, their exactness and how it ran."""
    total = len(mesh[0])
    mem = (1 << c.num_qubits) * 8 * total * 3
    if c.num_qubits <= dev.max_statevector_qubits() and mem < dev.memory_bytes * 0.5:
        binding = {k: np.full(total, v) for k, v in fixed.items()}
        binding.update(dict(zip(names, mesh)))
        ys = np.atleast_1d(StateVector(c.num_qubits, dev, batch=total).run(c, binding).expectation(obs))
        how = f"one batched state-vector pass ({total} circuits at once), exact up to complex64 rounding"
        return ys, Exactness("exact", notes="state vector, complex64 rounding"), how
    ys, kinds, worst = [], set(), Exactness("exact")
    for i in range(total):
        jobs.checkpoint(i, total)
        vals = {**fixed, **{nm: float(m[i]) for nm, m in zip(names, mesh)}}
        r = simulate(c, obs, params=vals, device=dev)
        ys.append(r.expectation)
        kinds.add(f"{r.plan.method} ({r.exactness.kind})")
        e = r.exactness
        if (RANK[e.kind], e.bound or 0, e.estimate or 0) > (RANK[worst.kind], worst.bound or 0, worst.estimate or 0):
            worst = e
    return np.array(ys), worst, f"{total} separate runs: {', '.join(sorted(kinds))}; exactness is the worst point's"


def record(c: Circuit, observable: str, names: list[str], grids: list[np.ndarray], values, fixed: dict, dev,
           exactness: Exactness, how: str, lo: dict, hi: dict, seconds: float) -> str:
    """Store a sweep as one run: its expectation is the minimum `lo`, info.sweep has the axes, min, max
    and how it ran, the values are saved as the array `sweep_values`, and the run is tagged `sweep`."""
    plan = make_plan(c.bind({**fixed, **lo["params"]}) if c.parameters else c, PauliSum.parse(observable), None, dev)
    axes = [{"param": nm, "start": float(gr[0]), "stop": float(gr[-1]), "points": len(gr)}
            for nm, gr in zip(names, grids)]
    info = {"sweep": {"axes": axes, "min": lo, "max": hi, "how": how, "values_file": "sweep_values"}}
    res = Result(plan=plan, expectation=lo["value"], exactness=exactness, seconds=seconds, info=info)
    with Store() as s:
        run_id = s.add_run(c, res, observable=observable, params=fixed, device=dev, sweep=axes)
        s.save_array(run_id, "sweep_values", np.asarray(values))
        s.tag(run_id, "sweep")
        return run_id
