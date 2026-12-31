"""Evaluation: a recipe scored on a suite split at p layers under a protocol.

For each instance: build the recipe's circuit on the instance's graph, minimise <C> with
C = sum over edges of w Z_a Z_b from 1 + restarts seeded starts (optimize.minimize, adjoint
gradients; complex64 under protocol 2, complex128 under protocol 1), and keep the best, whose
value is re-run in complex128: value, cut = (W - <C>) / 2, ratio = cut / optimum. Each value is
exact, but the optimiser may miss the family's best parameters, so a ratio means "at least".
An evaluation is stored with its key (recipe, suite, split, p, protocol, qtless version) and the
same key is served from the store; a stopped one keeps its finished instances and resumes.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
import uuid

import numpy as np

from . import fmt, suites
from .errors import HintedError
from .jobs import Cancelled, checkpoint
from .optimize import minimize
from .recipe import QAOA, build, recipe_id, validate

PROTOCOL = {"protocol": 2, "restarts": 8, "seed": 0, "max_iter": 200, "start": "uniform(0, pi)"}
STARTS = ("uniform(0, pi)",)
# protocol version -> precision the optimiser runs in; values are always re-run in complex128
DTYPES = {1: np.complex128, 2: np.complex64}
SPLITS = ("dev", "held_out")
TIE = 1e-6
EXACTNESS = ("at least: each value is exact at its parameters, but the optimiser may miss the best "
             "parameters, so every ratio is a lower bound for the recipe")

_HINT = ('a protocol is {"protocol": 2, "restarts": 8, "seed": 0, "max_iter": 200, "start": "uniform(0, pi)"}; '
         "leave it out for that default (protocol 1 is the same in double precision, as the first evaluations ran)")


class EvaluationError(HintedError):
    """An evaluation mistake, with where it is and how to fix it."""

    code, hint = "evaluation_invalid", _HINT


class NotComparable(EvaluationError):
    """Two evaluations of different settings (suite, split, p, protocol)."""

    def __init__(self, message: str):
        super().__init__("", message, "compare evaluations of the same suite, split, p and protocol")


def _whole(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def validate_protocol(protocol) -> dict:
    """The canonical protocol (defaults filled), or EvaluationError at `protocol.<field>`."""
    if protocol is None:
        return dict(PROTOCOL)
    if not isinstance(protocol, dict):
        raise EvaluationError("protocol", "a protocol is a JSON object")
    for k in sorted(set(protocol) - set(PROTOCOL), key=str):
        raise EvaluationError(f"protocol.{k}", f"unknown field {k!r}; the fields are {', '.join(PROTOCOL)}")
    out = {**PROTOCOL, **protocol}
    if isinstance(out["protocol"], bool) or out["protocol"] not in DTYPES:
        raise EvaluationError("protocol.protocol", f"unknown protocol version {out['protocol']!r}; use 2 (or 1)")
    if not _whole(out["restarts"]) or not 0 <= out["restarts"] <= 100:
        raise EvaluationError("protocol.restarts", f"restarts is a whole number from 0 to 100, got {out['restarts']!r}")
    if not _whole(out["seed"]) or out["seed"] < 0:
        raise EvaluationError("protocol.seed", f"seed is a whole number >= 0, got {out['seed']!r}")
    if not _whole(out["max_iter"]) or not 1 <= out["max_iter"] <= 10_000:
        raise EvaluationError("protocol.max_iter", f"max_iter is from 1 to 10000, got {out['max_iter']!r}")
    if out["start"] not in STARTS:
        raise EvaluationError("protocol.start", f"start must be one of {', '.join(STARTS)}, got {out['start']!r}")
    return out


def protocol_id(protocol) -> str:
    return hashlib.sha256(json.dumps(validate_protocol(protocol), sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _version() -> str:
    import qtless

    return qtless.__version__


def key(store, recipe, suite: str, p: int, split: str = "dev", protocol=None) -> dict:
    """The store key of an evaluation (also registers the recipe)."""
    canon = validate(recipe)
    rid = recipe_id(canon)
    store.add_recipe(rid, json.dumps(canon, sort_keys=True, separators=(",", ":")))
    if split not in SPLITS:
        raise EvaluationError("split", f"split is 'dev' or 'held_out', got {split!r}", "use split='dev' first")
    return {"recipe": rid, "suite": suites.get(store, suite)["id"], "split": split, "p": p,
            "protocol_id": protocol_id(protocol), "version": _version()}


def _cost(edges, weights) -> dict:
    out: dict[str, float] = {}
    for (a, b), w in zip(edges, weights):
        out[f"Z{a} Z{b}"] = out.get(f"Z{a} Z{b}", 0.0) + w
    return out


def _instance(recipe: dict, x: dict, p: int, protocol: dict, device) -> dict:
    t0 = time.perf_counter()
    graph = {"n": x["n"], "edges": x["edges"], "weights": x["weights"]}
    circ = build(recipe, graph, p)
    cost = _cost(x["edges"], x["weights"])
    names = circ.parameters
    if names:
        rng = np.random.default_rng([protocol["seed"], x["idx"]])
        start = dict(zip(names, map(float, rng.uniform(0, np.pi, len(names)))))
        dtype = DTYPES[protocol["protocol"]]
        res = minimize(circ, cost, start=start, device=device, max_iter=protocol["max_iter"],
                       restarts=protocol["restarts"], seed=int(rng.integers(2 ** 63)), dtype=dtype)
        value, params, calls = res.value, {k: float(v) for k, v in res.params.items()}, res.evaluations
        if dtype != np.complex128:
            from .api import simulate

            value = float(np.real(simulate(circ, cost, params=params, device=device, method="statevector",
                                           dtype=np.complex128).expectation))
    else:
        from .api import simulate

        value = float(np.real(simulate(circ, cost, device=device, dtype=np.complex128).expectation))
        params, calls = {}, 1
    cut = (sum(x["weights"]) - value) / 2
    return {"idx": x["idx"], "n": x["n"], "value": value, "cut": cut, "ratio": cut / x["optimum"],
            "params": params, "calls": calls, "num_params": len(names),
            "two_qubit_gates": sum(1 for op in circ.ops if len(op.qubits) == 2), "depth": circ.depth(),
            "seconds": time.perf_counter() - t0}


def _summary(results: list[dict]) -> dict:
    if not results:
        return {"instances": 0, "exactness": EXACTNESS}
    ratios = [r["ratio"] for r in results]
    by_n: dict[str, list[float]] = {}
    for r in results:
        by_n.setdefault(str(r["n"]), []).append(r["ratio"])
    mean = lambda k: sum(r[k] for r in results) / len(results)  # noqa: E731
    return {"instances": len(results), "mean_ratio": sum(ratios) / len(ratios), "worst_ratio": min(ratios),
            "by_n": {n: sum(v) / len(v) for n, v in by_n.items()}, "params": mean("num_params"),
            "two_qubit_gates": mean("two_qubit_gates"), "depth": mean("depth"),
            "calls": sum(r["calls"] for r in results), "exactness": EXACTNESS}


def evaluate(store, recipe, suite: str, p: int, split: str = "dev", protocol=None, device=None,
             progress=None) -> dict:
    """Score a recipe on a suite split; the stored evaluation when this key already has one.
    `progress(done, total)` is called per instance; a Cancelled job stores what it finished
    (status `stopped`) and the next call resumes from there."""
    k = key(store, recipe, suite, p, split, protocol)
    have = store.latest_evaluation(**k)
    if have is not None and have["status"] == "complete":
        return {**have, "cached": True}
    canon, proto = validate(recipe), validate_protocol(protocol)
    todo = [x for x in suites.get(store, suite)["instances"] if x["split"] == split]
    if not todo:
        raise EvaluationError("split", f"suite {suite!r} has no {split} instances", "evaluate on split='dev'")
    results = list(have["results"]) if have else []
    done = {r["idx"] for r in results}
    seconds = have["seconds"] if have else 0.0
    t0 = time.perf_counter()

    def save(status):
        e = {"id": uuid.uuid4().hex, **{f: k[f] for f in ("recipe", "suite", "split", "p", "protocol_id", "version")},
             "protocol": proto, "results": sorted(results, key=lambda r: r["idx"]), "summary": _summary(results),
             "status": status, "seconds": seconds + time.perf_counter() - t0, "created_at": fmt.now()}
        store.add_evaluation(e)
        return {**e, "cached": False}

    try:
        for x in todo:
            if progress is not None:
                progress(len(done), len(todo))
            checkpoint()
            if x["idx"] in done:
                continue
            results.append(_instance(canon, x, p, proto, device))
            done.add(x["idx"])
        if progress is not None:
            progress(len(done), len(todo))
    except Cancelled:
        if results:
            save("stopped")
        raise
    return save("complete")




def compare(a: dict, b: dict) -> dict:
    """Paired comparison: per instance d = ratio(a) - ratio(b); mean d, its standard error,
    wins / ties / losses (a tie is |d| < 1e-6). Refuses evaluations of different settings."""
    for f, what in (("suite", "suite"), ("split", "split"), ("p", "p"), ("protocol_id", "protocol")):
        if a.get(f) != b.get(f):
            raise NotComparable(f"the evaluations differ in {what} ({a.get(f)!r} vs {b.get(f)!r}); "
                                "only the same suite, split, p and protocol compare")
    if a.get("status") != "complete" or b.get("status") != "complete":
        raise NotComparable("both evaluations must be complete; run the stopped one again to finish it")
    rb = {r["idx"]: r["ratio"] for r in b["results"]}
    d = [r["ratio"] - rb[r["idx"]] for r in a["results"] if r["idx"] in rb]
    if not d:
        raise NotComparable("the evaluations share no instances")
    mean = sum(d) / len(d)
    se = math.sqrt(sum((x - mean) ** 2 for x in d) / (len(d) - 1) / len(d)) if len(d) > 1 else 0.0
    return {"mean_d": mean, "se": se, "instances": len(d), "wins": sum(x >= TIE for x in d),
            "ties": sum(abs(x) < TIE for x in d), "losses": sum(x <= -TIE for x in d)}


def versus_reference(store, e: dict, reference=None, device=None) -> dict:
    """Evaluate the reference (default: the built-in QAOA recipe) in e's setting, then compare."""
    name = store.conn.execute("SELECT name FROM suites WHERE id = ?", (e["suite"],)).fetchone()[0]
    ref = evaluate(store, reference or QAOA, name, e["p"], e["split"], e["protocol"], device=device)
    return {"reference": ref, "comparison": compare(e, ref)}
