"""Suites: named, frozen lists of MaxCut instances to score recipes on.

A spec {"suite": 1, "name", "graphs": {"kind", ...}, "weights"?, "held_out"?} is generated once
with numpy's seeded generator; each instance's optimum comes from baselines.maxcut, and the
instances are stored (store schema v7). After that the generator is never run again for the
suite, so changing it cannot change a stored suite. Suite id = SHA-256 of the instances.
"""
from __future__ import annotations

import hashlib
import json
import re

import numpy as np

from . import baselines
from .errors import HintedError

VERSION = 1
FIELDS = {"suite", "name", "graphs", "weights", "held_out"}
GRAPH_KINDS = {  # kind -> its own fields besides kind, n, per_n, seed
    "random_regular": {"degree"}, "erdos_renyi": {"p_edge"}, "ring": set(), "line": set(), "complete": set(),
}
WEIGHTS = ("unit", "uniform(0,1)")
MAX_NODES = 26  # exhaustive optimum, fast exact scoring
MAX_INSTANCES = 64
MAX_DRAWS = 1000  # redraws per instance (disconnected graph, failed regular pairing)

BUILTIN = {
    "3reg-small": {"suite": 1, "name": "3reg-small", "weights": "unit", "held_out": 0.25,
                   "graphs": {"kind": "random_regular", "degree": 3, "n": [10, 12, 14, 16], "per_n": 4, "seed": 1}},
    "3reg-medium": {"suite": 1, "name": "3reg-medium", "weights": "unit", "held_out": 0.25,
                    "graphs": {"kind": "random_regular", "degree": 3, "n": [18, 20, 22, 24], "per_n": 4, "seed": 2}},
}

_HINT = ('a suite is {"suite": 1, "name": ..., "graphs": {"kind": "random_regular", "degree": 3, "n": [10, 12], '
         '"per_n": 4, "seed": 1}, "weights": "unit", "held_out": 0.25}')
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


class SuiteError(HintedError):
    """A suite mistake, with where it is (a JSON path) and how to fix it."""

    code, hint = "suite_invalid", _HINT


def _int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _unknown(obj: dict, allowed: set, base: str):
    for k in sorted(set(obj) - allowed, key=str):
        raise SuiteError(f"{base}{k}", f"unknown field {k!r}; the fields are {', '.join(sorted(allowed))}")


def _connected(n: int, edges) -> bool:
    adj = [[] for _ in range(n)]
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    seen, todo = {0}, [0]
    while todo:
        for u in adj[todo.pop()]:
            if u not in seen:
                seen.add(u)
                todo.append(u)
    return len(seen) == n


def _edge_list(graphs: dict) -> dict:
    _unknown(graphs, {"kind", "edges", "n"}, "graphs.")
    edges = graphs.get("edges")
    if not isinstance(edges, list) or not edges:
        raise SuiteError("graphs.edges", "edges is a non-empty list of [a, b] pairs")
    seen = set()
    for k, e in enumerate(edges):
        if not (isinstance(e, list) and len(e) == 2 and all(_int(q) and q >= 0 for q in e) and e[0] != e[1]):
            raise SuiteError(f"graphs.edges[{k}]", f"{e!r} is not an edge [a, b] between two different nodes")
        if frozenset(e) in seen:
            raise SuiteError(f"graphs.edges[{k}]", f"the edge {e!r} repeats an earlier one")
        seen.add(frozenset(e))
    n = graphs.get("n", 1 + max(q for e in edges for q in e))
    if not _int(n) or not 2 <= n <= MAX_NODES or any(q >= n for e in edges for q in e):
        raise SuiteError("graphs.n", f"n must cover every node and be at most {MAX_NODES}, got {n!r}")
    if not _connected(n, edges):
        raise SuiteError("graphs.edges", "the graph is not connected; MaxCut suites use connected graphs")
    return {"kind": "edges", "edges": [list(e) for e in edges], "n": n}


def validate(spec) -> dict:
    """The canonical spec (defaults filled), or SuiteError naming the JSON path of the first mistake."""
    if not isinstance(spec, dict):
        raise SuiteError("", "a suite spec is a JSON object")
    _unknown(spec, FIELDS, "")
    if spec.get("suite") != VERSION or isinstance(spec.get("suite"), bool):
        raise SuiteError("suite", f"unknown suite version {spec.get('suite')!r}; set \"suite\": 1")
    name = spec.get("name")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise SuiteError("name", f"a suite needs a name of letters, digits, '_', '.' or '-' (up to 64), got {name!r}")
    graphs = spec.get("graphs")
    if not isinstance(graphs, dict):
        raise SuiteError("graphs", "graphs is a JSON object with a kind")
    kind = graphs.get("kind")
    if kind == "edges":
        g = _edge_list(graphs)
    elif kind in GRAPH_KINDS:
        _unknown(graphs, {"kind", "n", "per_n", "seed"} | GRAPH_KINDS[kind], "graphs.")
        sizes = graphs.get("n")
        sizes = [sizes] if _int(sizes) else sizes
        low = 3 if kind == "ring" else 2
        if not isinstance(sizes, list) or not sizes or not all(_int(n) and low <= n <= MAX_NODES for n in sizes):
            raise SuiteError("graphs.n", f"n is a size or a list of sizes from {low} to {MAX_NODES} nodes, "
                                         f"got {graphs.get('n')!r}")
        per_n, seed = graphs.get("per_n", 1), graphs.get("seed", 0)
        if not _int(per_n) or per_n < 1 or per_n * len(sizes) > MAX_INSTANCES:
            raise SuiteError("graphs.per_n", f"per_n must be at least 1, with at most {MAX_INSTANCES} instances in "
                                             f"all ({len(sizes)} sizes x {per_n!r})")
        if not _int(seed) or seed < 0:
            raise SuiteError("graphs.seed", f"seed must be a whole number >= 0, got {seed!r}")
        g = {"kind": kind, "n": sizes, "per_n": per_n, "seed": seed}
        if kind == "random_regular":
            d = graphs.get("degree")
            if not _int(d) or d < 1:
                raise SuiteError("graphs.degree", f"random_regular needs a degree >= 1, got {d!r}")
            for n in sizes:
                if d >= n or n * d % 2:
                    raise SuiteError("graphs.n", f"a {d}-regular graph needs n > {d} and n * degree even, got n = {n}")
            g["degree"] = d
        if kind == "erdos_renyi":
            pe = graphs.get("p_edge")
            if not _number(pe) or not 0 < pe <= 1:
                raise SuiteError("graphs.p_edge", f"p_edge is the edge probability, in (0, 1], got {pe!r}")
            g["p_edge"] = float(pe)
    else:
        raise SuiteError("graphs.kind", f"{kind!r} is not a graph kind; use one of "
                                        f"{', '.join(sorted(GRAPH_KINDS))} or edges")
    weights = spec.get("weights", "unit")
    if weights not in WEIGHTS:
        raise SuiteError("weights", f"weights is 'unit' or 'uniform(0,1)', got {weights!r}")
    held = spec.get("held_out", 0.25)
    if not _number(held) or not 0 <= held < 1:
        raise SuiteError("held_out", f"held_out is the share set aside, from 0 up to (not including) 1, got {held!r}")
    return {"suite": VERSION, "name": name, "graphs": g, "weights": weights, "held_out": held}


def _random_regular(rng, n: int, degree: int):
    """A random simple degree-regular graph by pairing stubs, or None when the pairing failed."""
    stubs = rng.permutation(np.repeat(np.arange(n), degree))
    edges = {tuple(sorted((int(a), int(b)))) for a, b in stubs.reshape(-1, 2)}
    if len(edges) != n * degree // 2 or any(a == b for a, b in edges):
        return None
    return sorted(edges)


def _draw(kind: str, g: dict, rng, n: int):
    if kind == "ring":
        return [(v, v + 1) for v in range(n - 1)] + [(0, n - 1)]
    if kind == "line":
        return [(v, v + 1) for v in range(n - 1)]
    if kind == "complete":
        return [(a, b) for a in range(n) for b in range(a + 1, n)]
    if kind == "random_regular":
        return _random_regular(rng, n, g["degree"])
    pairs = [(a, b) for a in range(n) for b in range(a + 1, n)]
    keep = rng.random(len(pairs)) < g["p_edge"]
    return [p for p, k in zip(pairs, keep) if k]


def _graphs(g: dict) -> list[tuple[int, list]]:
    if g["kind"] == "edges":
        return [(g["n"], g["edges"])]
    rng, out = np.random.default_rng([g["seed"], 0]), []
    for n in g["n"]:
        for _ in range(g["per_n"]):
            for _draw_no in range(MAX_DRAWS):  # redraws come from the same stream, so stay deterministic
                edges = _draw(g["kind"], g, rng, n)
                if edges and _connected(n, edges):
                    break
            else:
                raise SuiteError("graphs", f"no connected {g['kind']} graph on {n} nodes in {MAX_DRAWS} draws")
            out.append((n, sorted([min(a, b), max(a, b)] for a, b in edges)))
    return out


def _split(sizes: list[int], held: float, seed: int) -> list[str]:
    """dev / held_out per instance: chosen per graph size, so with 2+ graphs per size and held > 0
    every size is in both splits; with one per size, chosen over all instances."""
    rng, split = np.random.default_rng([seed, 2]), ["dev"] * len(sizes)
    groups = [[i for i, n in enumerate(sizes) if n == m] for m in dict.fromkeys(sizes)]
    if all(len(grp) == 1 for grp in groups):
        groups = [list(range(len(sizes)))]
    for grp in groups:
        k = round(held * len(grp))
        if held > 0 and len(grp) >= 2:
            k = min(max(k, 1), len(grp) - 1)
        for i in rng.choice(grp, size=k, replace=False):
            split[int(i)] = "held_out"
    return split


def generate(spec) -> list[dict]:
    """Every instance of a spec, with its optimum and split (no store involved)."""
    canon = validate(spec)
    g = canon["graphs"]
    graphs = _graphs(g)
    wrng = np.random.default_rng([g.get("seed", 0), 1])
    seed = g.get("seed", 0)
    split = _split([n for n, _ in graphs], canon["held_out"], seed)
    out = []
    for idx, (n, edges) in enumerate(graphs):
        weights = [1.0] * len(edges) if canon["weights"] == "unit" else [float(w) for w in wrng.random(len(edges))]
        best = baselines.maxcut([[a, b, w] for (a, b), w in zip(edges, weights)], n)
        if not best.optimal:
            raise SuiteError("graphs", f"the optimum of instance {idx} could not be proved ({best.method})")
        out.append({"idx": idx, "n": n, "edges": edges, "weights": weights, "optimum": float(best.value),
                    "split": split[idx]})
    return out


def suite_id(instances: list[dict]) -> str:
    return hashlib.sha256(json.dumps(instances, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def create(store, spec) -> dict:
    """Generate and freeze a suite; the stored one when this name already holds the same spec."""
    canon = validate(spec)
    have = store.suite(canon["name"])
    if have is None:
        instances = generate(canon)
        try:
            store.add_suite(suite_id(instances), canon["name"], canon, instances)
        except ValueError:  # created meanwhile by another process
            pass
        have = store.suite(canon["name"])
    if have["spec"] != canon:
        raise SuiteError("name", f"a suite named {canon['name']!r} already exists with another spec",
                         "pick another name; suite_get shows the existing one")
    return have


def get(store, name: str) -> dict:
    """A stored suite; a built-in one is created on first use."""
    have = store.suite(name) if isinstance(name, str) else None
    if have is not None:
        return have
    if name in BUILTIN:
        return create(store, BUILTIN[name])
    raise SuiteError("suite", f"no suite named {name!r}; the built-in ones are {', '.join(BUILTIN)}",
                     "suite_list shows the suites; suite_create makes one")


def instance_graph(store, name: str, k) -> dict:
    """Instance k of a suite as a recipe graph {n, edges, weights}."""
    xs = get(store, name)["instances"]
    if not _int(k) or not 0 <= k < len(xs):
        raise SuiteError("instance", f"instance must be one of 0..{len(xs) - 1}, got {k!r}",
                         "suite_get lists the instances")
    x = xs[k]
    return {"n": x["n"], "edges": x["edges"], "weights": x["weights"]}
