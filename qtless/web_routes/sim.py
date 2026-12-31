"""The simulation routes: what the page needs to draw and run a circuit. /api/info, /api/examples
and /api/tutorials are its reference data, /api/parse the diagram, /api/plan, /api/run, /api/sweep
and /api/cancel the simulations, serialised on the GPU lock with the chat's and the search runs'.
Running is open to every network the server listens on; recording a run (record or project) writes
the store, which /api/runs reads back from this machine and the tailnet only, so it follows that rule."""
from __future__ import annotations

import json
import math
import time

import numpy as np

from .. import __version__, examples, fmt, jobs, qasm, sweep
from ..api import RequestError, check_request, plan_for, simulate
from ..device import PROFILES_GB, get_device
from ..gates import GATES
from ..planner import fmt_bytes
from ..statevector import StateVector
from .route import WEB, ApiError, Route
from .workspace import current

WEB_DIAGRAM_MAX_OPS = 4000
DEFAULT_DEVICE = "auto"  # what a request without `device` runs on; server.main sets it from --device
_compute_lock = jobs.GPU  # one simulation at a time: they share the GPU (with the chat and search runs)
_jobs: dict[str, jobs.Job] = {}  # job id (chosen by the page) -> the run or sweep it names


def _circuit(body):
    try:
        return qasm.parse(body.get("qasm", ""))
    except qasm.QasmError as e:
        raise ApiError(str(e), line=e.line) from None


def _observable(body, c, shots):
    """The observable (None for shots only) after api.check_request; its mistakes are 400s."""
    try:
        return check_request(c, (body.get("observable") or "").strip() or None, shots)
    except RequestError as e:
        raise ApiError(str(e)) from None


def _shots(body):
    s = body.get("shots")
    if s in (None, "", 0):
        return None
    s = int(s)
    if not 0 < s <= 1_000_000:
        raise ApiError("shots must be between 1 and 1,000,000")
    return s


def _device(body):
    return get_device(body.get("device") or DEFAULT_DEVICE)


def _plan_json(p, dev):
    return {
        "method": p.method, "exact": p.exact, "reason": p.reason,
        "memory_bytes": p.memory_bytes, "memory": fmt_bytes(p.memory_bytes),
        "device": p.device, "device_memory_bytes": dev.memory_bytes, "device_memory": fmt_bytes(dev.memory_bytes),
        "details": {k: str(v) for k, v in p.details.items()}, "alternatives": p.alternatives,
    }


def _param_values(body, circ):
    vals = body.get("params") or {}
    out = {}
    for name in circ.parameters:
        try:
            out[name] = float(vals.get(name, 0.5))
        except (TypeError, ValueError):
            raise ApiError(f"parameter {name} must be a number") from None
    return out


def _as_job(body, fn):
    """fn() as a jobs.Job that POST /api/cancel {job} can stop, serialised with the other runs.
    A cancel that arrives while it waits for the lock stops the wait (a search run may hold it for minutes)."""
    jid = str(body.get("job") or "")
    job = jobs.Job()
    if jid:
        _jobs[jid] = job
    try:
        while not _compute_lock.acquire(timeout=0.1):  # a search run's evaluation may hold it for minutes
            if job.cancelled:
                raise jobs.Cancelled("cancelled while waiting for the GPU")
        try:
            return job.run(fn)
        finally:
            _compute_lock.release()
    except jobs.Cancelled as e:
        _join(body.get("project"), getattr(e, "run_id", None))
        raise ApiError(f"stopped: {e}", 409, stopped=True, run_id=getattr(e, "run_id", None)) from None
    finally:
        if jid:
            _jobs.pop(jid, None)


def _join(project, run_id):
    """Add a recorded run to `project`, creating the project if it is new (as the MCP tools do)."""
    if not project or not run_id:
        return
    from ..store import Store

    with Store() as s:
        s.ensure_project(project)
        s.add_to_project(project, run_id)


# -- endpoints ------------------------------------------------------------------
def api_info(_body):
    dev = get_device(DEFAULT_DEVICE)
    return {
        "name": "Qtless", "version": __version__, "workspace": str(current().root),
        "device": {"name": dev.name, "gpu": dev.is_gpu, "memory": fmt_bytes(dev.memory_bytes),
                   "sv_limit": dev.max_statevector_qubits()},
        "profiles": [{"id": k, "memory_gb": v} for k, v in PROFILES_GB.items()],
        "gates": [{"name": g.name, "qubits": g.num_qubits, "params": g.num_params} for g in GATES.values()],
    }


def api_examples(_body):
    return {"examples": examples.listing()}


def api_tutorials(_body):
    """The tutorials' index: chapters of {id, title, summary, file}; each file is served
    from /tutorials/<file>, its pictures from /tutorials/img/."""
    f = WEB / "tutorials" / "index.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"chapters": []}


def api_example(body):
    if body.get("id") not in examples.EXAMPLES:
        raise ApiError("unknown example")
    return examples.build(body["id"], body.get("knobs"))


def api_parse(body):
    lines = []
    try:
        c = qasm.parse(body.get("qasm", ""), lines=lines)
    except qasm.QasmError as e:
        raise ApiError(str(e), line=e.line) from None
    ops = None
    if len(c.ops) <= WEB_DIAGRAM_MAX_OPS:
        ops = [{"name": o.name, "qubits": list(o.qubits), "params": [qasm.fmt_param(p) for p in o.params], "line": ln}
               for o, ln in zip(c.ops, lines)]
    return {"num_qubits": c.num_qubits, "num_ops": len(c.ops), "depth": c.depth(), "counts": c.counts(),
            "parameters": c.parameters, "ops": ops}


def api_plan(body):
    c = _circuit(body)
    shots = _shots(body)
    obs = _observable(body, c, shots)
    dev = _device(body)
    if c.parameters:
        c = c.bind(_param_values(body, c))
    try:
        p = plan_for(c, obs, shots, dev, max_bond=int(body.get("max_bond") or 1024),
                     depolarizing=float(body.get("depolarizing") or 0))
    except ValueError as e:
        raise ApiError(str(e)) from None
    return {"plan": _plan_json(p, dev)}


def api_run(body):
    c = _circuit(body)
    shots = _shots(body)
    obs = _observable(body, c, shots)
    dev = _device(body)
    params = _param_values(body, c)
    method = body.get("method") or "auto"
    project = body.get("project") or None
    try:
        r = _as_job(body, lambda: simulate(
            c, obs, shots=shots, params=params or None, device=dev, method=method,
            max_bond=int(body.get("max_bond") or 1024), min_coeff=float(body.get("min_coeff") or 1e-5),
            depolarizing=float(body.get("depolarizing") or 0), seed=body.get("seed"),
            record=bool(body.get("record") or project)))
    except MemoryError as e:
        raise ApiError(str(e)) from None
    except ValueError as e:
        raise ApiError(str(e)) from None
    _join(project, r.run_id)
    out = {"plan": _plan_json(r.plan, dev), "seconds": r.seconds, "expectation": r.expectation,
           "error_bound": r.error_bound, "fidelity": r.fidelity, "exactness": r.exactness.as_dict(),
           "explain": r.explain(),
           "info": r.info, "run_id": r.run_id}
    if r.counts is not None:
        out.update(fmt.counts(r.counts))
    # amplitudes for small exact runs
    if c.num_qubits <= 8 and r.plan.method == "statevector":
        sv = StateVector(c.num_qubits, "cpu", dtype=np.complex128).run(c.bind(params) if params else c)
        psi = sv.statevector()
        out["amplitudes"] = [[format(i, f"0{c.num_qubits}b"), float(a.real), float(a.imag)]
                             for i, a in enumerate(psi) if abs(a) > 1e-9][:256]
    return out


def api_sweep(body):
    c = _circuit(body)
    if not (body.get("observable") or "").strip():
        raise ApiError("a sweep needs an observable")
    obs = _observable(body, c, None)
    name = body.get("param")
    if name not in c.parameters:
        raise ApiError(f"choose a parameter to sweep ({', '.join(c.parameters) or 'none in this circuit'})")
    points = int(body.get("points") or 41)
    if not 2 <= points <= 1001:
        raise ApiError("points must be between 2 and 1001")
    xs = np.linspace(float(body.get("start", 0)), float(body.get("stop", math.pi)), points)
    fixed = {k: v for k, v in _param_values(body, c).items() if k != name}
    dev = _device(body)
    project = body.get("project") or None
    t = time.perf_counter()
    ys, exactness, how = _as_job(body, lambda: sweep.points(c, obs, [name], [xs], fixed, dev))
    seconds = time.perf_counter() - t
    out = {"x": xs.tolist(), "y": ys.tolist(), "param": name, "seconds": seconds, "how": how,
           "exactness": exactness.as_dict(), "run_id": None}
    if body.get("record") or project:
        lo, hi = (sweep.point([name], [xs], ys, int(i)) for i in (np.argmin(ys), np.argmax(ys)))
        out["run_id"] = sweep.record(c, body["observable"].strip(), [name], [xs], ys, fixed, dev, exactness, how,
                                     lo, hi, seconds)
        _join(project, out["run_id"])
    return out


def api_cancel(body):
    job = _jobs.get(str(body.get("job") or ""))
    if job is not None:
        job.cancel()
    return {"cancelled": job is not None}


def _recording(body, refused):
    """Private for the bodies that write the store (record, project); the result alone is open."""
    if not (isinstance(body, dict) and (body.get("record") or body.get("project"))):
        return None
    return refused.replace("the chat is", "recording runs is") + "; run without record (or project) to get the result only"


ROUTES = {
    ("GET", "/api/info"): Route(api_info),
    ("GET", "/api/examples"): Route(api_examples),
    ("GET", "/api/tutorials"): Route(api_tutorials),
    ("POST", "/api/example"): Route(api_example),
    ("POST", "/api/parse"): Route(api_parse),
    ("POST", "/api/plan"): Route(api_plan),
    ("POST", "/api/run"): Route(api_run, private=_recording),
    ("POST", "/api/sweep"): Route(api_sweep, private=_recording),
    ("POST", "/api/cancel"): Route(api_cancel),
}
