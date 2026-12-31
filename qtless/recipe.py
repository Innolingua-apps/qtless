"""Circuit recipes: a declarative JSON language for circuit families over a graph.

A recipe {"recipe": 1, "name"?, "init"?, "layer", "final"?} lists steps
{"gate", "on": "nodes" | "edges", "angle"?}; build(recipe, graph, p) runs init once, layer p
times and final once. Angles are linear in at most one parameter (circuit.Param is
scale * name + offset), with the constants pi and w (the edge's weight) and the placeholders
{l} (layer), {e} (edge index) and {v} (node index) in parameter names.
Reference: qtless/recipes.md.
"""
from __future__ import annotations

import hashlib
import json
import math
import re

import numpy as np

from .circuit import Circuit, Param
from .errors import HintedError
from .families import MAX_QUBITS
from .gates import GATES

# a linear form: {(param template or None, power of w, power of pi): coefficient}


class RecipeError(HintedError):
    """A recipe mistake, with where it is (a JSON path) and how to fix it."""

    code = "recipe_invalid"


_ANGLE_HINT = "an angle is c*param + d with numbers, pi and w (edge steps), e.g. '2*w*gamma{l}' or 'pi/2'"
_TOKEN = re.compile(r"\s*(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
                    r"|(?P<name>[A-Za-z_](?:[A-Za-z0-9_]|\{[lev]\})*)|(?P<op>[-+*/()]))")


def _fail(message: str) -> RecipeError:
    return RecipeError("", message, _ANGLE_HINT)


def _tokens(text: str) -> list[tuple[str, str]]:
    out, k = [], 0
    text = text.rstrip()
    while k < len(text):
        m = _TOKEN.match(text, k)
        if not m or m.end() == k:
            raise _fail(f"unexpected {text[k:].strip()[:12]!r} in {text!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        k = m.end()
    return out


def _clean(lin: dict) -> dict:
    return {k: c for k, c in lin.items() if c != 0.0}


def _add(a: dict, b: dict, sign: float = 1.0) -> dict:
    out = dict(a)
    for k, c in b.items():
        out[k] = out.get(k, 0.0) + sign * c
    return _clean(out)


def _mul(a: dict, b: dict) -> dict:
    out: dict = {}
    for (pa, wa, qa), ca in a.items():
        for (pb, wb, qb), cb in b.items():
            if pa and pb:
                raise _fail("not linear: a parameter times a parameter")
            k = (pa or pb, wa + wb, qa + qb)
            out[k] = out.get(k, 0.0) + ca * cb
    return _clean(out)


def _div(a: dict, b: dict) -> dict:
    if not b:
        raise _fail("division by zero")
    if len(b) != 1 or any(p or wp for (p, wp, _q) in b):
        raise _fail("can only divide by numbers and pi, not by a parameter or w")
    ((_, _, qb), cb), = b.items()
    return _clean({(p, wp, q - qb): c / cb for (p, wp, q), c in a.items()})


class _Parser:
    def __init__(self, text: str):
        self.text, self.toks, self.k = text, _tokens(text), 0

    def peek(self):
        return self.toks[self.k] if self.k < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        self.k += 1
        return tok

    def expr(self) -> dict:
        lin = self.term()
        while self.peek()[1] in ("+", "-"):
            sign = 1.0 if self.take()[1] == "+" else -1.0
            lin = _add(lin, self.term(), sign)
        return lin

    def term(self) -> dict:
        lin = self.factor()
        while self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            rhs = self.factor()
            lin = _mul(lin, rhs) if op == "*" else _div(lin, rhs)
        return lin

    def factor(self) -> dict:
        kind, val = self.take()
        if kind == "num":
            if not math.isfinite(float(val)):
                raise _fail(f"{val} is not a finite number")
            return _clean({(None, 0, 0): float(val)})
        if kind == "name":
            if val == "pi":
                return {(None, 0, 1): 1.0}
            if val == "w":
                return {(None, 1, 0): 1.0}
            return {(val, 0, 0): 1.0}
        if val == "-":
            return {k: -c for k, c in self.factor().items()}
        if val == "(":
            lin = self.expr()
            if self.take()[1] != ")":
                raise _fail(f"expected ')' in {self.text!r}")
            return lin
        raise _fail(f"unexpected {val!r} in {self.text!r}" if val else f"{self.text!r} ends too early")


def parse_angle(text: str) -> dict:
    """The linear form of an angle expression; RecipeError (no path) when it is not one."""
    if not text.strip():
        raise _fail("an angle cannot be empty")
    p = _Parser(text)
    lin = p.expr()
    if p.k != len(p.toks):
        raise _fail(f"unexpected {p.peek()[1]!r} in {text!r}")
    if len({k[0] for k in lin if k[0]}) > 1:
        raise _fail(f"{text!r} uses more than one parameter; an angle is linear in one parameter")
    if not all(math.isfinite(c) for c in lin.values()):
        raise _fail(f"{text!r} does not give a finite number")
    return lin


def _num(x: float) -> str:
    r = repr(float(x) + 0.0)
    return r[:-2] if r.endswith(".0") else r


def _term(key, c: float) -> str:
    p, wp, qp = key
    names = ["w"] * wp + ["pi"] * max(qp, 0) + ([p] if p else [])
    parts = ([_num(abs(c))] if abs(c) != 1.0 or not names else []) + names
    return "*".join(parts) + "/pi" * max(-qp, 0)


def angle_text(lin: dict) -> str:
    """Canonical text: parameter terms first, then constants, each ordered by its powers."""
    keys = sorted(lin, key=lambda k: (k[0] is None, k[0] or "", k[1], k[2]))
    if not keys:
        return "0"
    out = ""
    for i, k in enumerate(keys):
        c, t = lin[k], _term(k, lin[k])
        out += ("-" if c < 0 else "") + t if i == 0 else (" - " if c < 0 else " + ") + t
    return out


def _expand(template: str, l, e, v) -> str:
    for mark, val in (("{l}", l), ("{e}", e), ("{v}", v)):
        if mark in template:
            template = template.replace(mark, str(val))
    return template


def angle_value(lin: dict, w: float, l: int | None, e: int | None, v: int | None):
    """The gate angle for one place: a float, or a Param when the form has a parameter."""
    name, scale, offset = None, 0.0, 0.0
    for (p, wp, qp), c in lin.items():
        val = c * w ** wp * math.pi ** qp
        if p:
            name, scale = _expand(p, l, e, v), scale + val
        else:
            offset += val
    return Param(name, scale, offset) if name and scale != 0.0 else offset


VERSION = 1
SECTIONS = ("init", "layer", "final")
FIELDS = {"recipe", "name", *SECTIONS}
STEP_FIELDS = {"gate", "on", "angle"}
SELECTORS = ("nodes", "edges")
GATE_NAMES = sorted(n for n, g in GATES.items() if g.num_qubits <= 2 and g.num_params <= 1)

QAOA = {"recipe": 1, "name": "qaoa",
        "init": [{"gate": "h", "on": "nodes"}],
        "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
                  {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}

_CRAMPED = re.compile(r"(?:\d|\{[lev]\})\{[lev]\}|\{[lev]\}\d")
_STEP_HINT = 'a step is {"gate": name, "on": "nodes" | "edges", "angle": text} (angle only for rotation gates)'


def _unknown(obj: dict, allowed: set, base: str):
    for k in sorted(set(obj) - allowed, key=str):
        raise RecipeError(f"{base}.{k}" if base else str(k), f"unknown field {k!r}",
                          f"the fields are {', '.join(sorted(allowed))}")


def _step(step, path: str, section: str) -> dict:
    if not isinstance(step, dict):
        raise RecipeError(path, "a step is a JSON object", _STEP_HINT)
    _unknown(step, STEP_FIELDS, path)
    gate = str(step.get("gate", "")).lower()
    if gate not in GATE_NAMES:
        raise RecipeError(f"{path}.gate", f"{step.get('gate')!r} is not a recipe gate",
                          f"use one of {', '.join(GATE_NAMES)}")
    g = GATES[gate]
    on = step.get("on")
    if on not in SELECTORS:
        raise RecipeError(f"{path}.on", f"{on!r} is not a selector; use 'nodes' or 'edges'", _STEP_HINT)
    if g.num_qubits == 2 and on != "edges":
        raise RecipeError(f"{path}.on", f"{gate} is a two-qubit gate, so it runs on 'edges'", _STEP_HINT)
    if g.num_qubits == 1 and on != "nodes":
        raise RecipeError(f"{path}.on", f"{gate} is a one-qubit gate, so it runs on 'nodes'", _STEP_HINT)
    out = {"gate": gate, "on": on}
    if g.num_params == 0:
        if step.get("angle") is not None:
            raise RecipeError(f"{path}.angle", f"{gate} takes no angle", "remove the angle")
        return out
    if "angle" not in step:
        raise RecipeError(f"{path}.angle", f"{gate} needs an angle", _ANGLE_HINT)
    text = step["angle"]
    if isinstance(text, bool) or not isinstance(text, (str, int, float)):
        raise RecipeError(f"{path}.angle", "an angle is text or a number", _ANGLE_HINT)
    if isinstance(text, float) and not math.isfinite(text):
        raise RecipeError(f"{path}.angle", f"{text} is not a finite number", _ANGLE_HINT)
    try:
        lin = parse_angle(str(text))
    except RecipeError as e:
        raise RecipeError(f"{path}.angle", e.message, e.hint) from None
    for (p, wp, _q) in lin:
        if p and p.lower() in ("pi", "w"):
            raise RecipeError(f"{path}.angle", f"{p!r} reads as a parameter; the constants pi and w are lower case",
                              f"write {p.lower()}")
        if p and _CRAMPED.search(p):
            raise RecipeError(f"{path}.angle", f"in {p!r} a placeholder touches a digit or another placeholder, "
                              "so different places could get the same name; separate them",
                              "put a letter or _ between them, e.g. gamma{l}_{e}")
        if wp and on != "edges":
            raise RecipeError(f"{path}.angle", "w is the edge weight, so it is only allowed in edge steps",
                              "drop w, or run the step on 'edges'")
        if p and "{l}" in p and section != "layer":
            raise RecipeError(f"{path}.angle", "{l} (the layer number) is only allowed in 'layer' steps",
                              "remove {l} from the parameter name")
        if p and "{e}" in p and on != "edges":
            raise RecipeError(f"{path}.angle", "{e} (the edge index) is only allowed in edge steps",
                              "use {v} for one parameter per node")
        if p and "{v}" in p and on != "nodes":
            raise RecipeError(f"{path}.angle", "{v} (the node index) is only allowed in node steps",
                              "use {e} for one parameter per edge")
    out["angle"] = angle_text(lin)
    return out


def validate(recipe) -> dict:
    """The canonical recipe (defaults filled, name dropped, angles in normal form), or RecipeError
    naming the JSON path of the first mistake."""
    if not isinstance(recipe, dict):
        raise RecipeError("", "a recipe is a JSON object",
                          'start from {"recipe": 1, "layer": [...]}; recipe_help (qtless/recipes.md) has the grammar and examples')
    _unknown(recipe, FIELDS, "")
    if recipe.get("recipe") != VERSION or isinstance(recipe.get("recipe"), bool):
        raise RecipeError("recipe", f"unknown language version {recipe.get('recipe')!r}",
                          'set "recipe": 1 (the only version so far)')
    if "name" in recipe and not isinstance(recipe["name"], str):
        raise RecipeError("name", "a name is text", "give the recipe a short name, or leave it out")
    out = {"recipe": VERSION}
    for section in SECTIONS:
        steps = recipe.get(section, [])
        if not isinstance(steps, list):
            raise RecipeError(section, "a section is a list of steps", _STEP_HINT)
        if section == "layer" and not steps:
            raise RecipeError(section, "a recipe needs at least one step in 'layer'", _STEP_HINT)
        out[section] = [_step(s, f"{section}[{i}]", section) for i, s in enumerate(steps)]
    return out


def canonical_json(recipe) -> str:
    return json.dumps(validate(recipe), sort_keys=True, separators=(",", ":"))


def recipe_id(recipe) -> str:
    """SHA-256 hex of the canonical JSON: the same recipe always has the same id."""
    return hashlib.sha256(canonical_json(recipe).encode()).hexdigest()


MAX_P = 100
_GRAPH_HINT = 'a graph is {"n": nodes, "edges": [[a, b], ...], "weights": [w, ...] (optional)}'


def graph_of(graph) -> tuple[int, list[tuple[int, int]], list[float]]:
    """(n, edges, weights) of a graph object; weights default to 1."""
    if not isinstance(graph, dict):
        raise RecipeError("graph", "a graph is a JSON object", _GRAPH_HINT)
    for k in sorted(set(graph) - {"n", "edges", "weights"}, key=str):
        raise RecipeError(f"graph.{k}", f"unknown field {k!r}", _GRAPH_HINT)
    n = graph.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise RecipeError("graph.n", f"n must be a positive whole number, got {n!r}", _GRAPH_HINT)
    if not isinstance(graph.get("edges", []), list):
        raise RecipeError("graph.edges", "edges is a list of [a, b] pairs", _GRAPH_HINT)
    if n > MAX_QUBITS:
        raise RecipeError("graph.n", f"n is at most {MAX_QUBITS}, got {n}", _GRAPH_HINT)
    edges = []
    for k, e in enumerate(graph.get("edges", [])):
        ok = isinstance(e, (list, tuple)) and len(e) == 2 and all(
            isinstance(q, int) and not isinstance(q, bool) for q in e)
        if not ok or e[0] == e[1] or not (0 <= e[0] < n and 0 <= e[1] < n):
            raise RecipeError(f"graph.edges[{k}]", f"{e!r} is not an edge between two nodes 0..{n - 1}",
                              _GRAPH_HINT)
        edges.append((e[0], e[1]))
    weights = graph.get("weights")
    if weights is None:
        weights = [1.0] * len(edges)
    elif (not isinstance(weights, list) or len(weights) != len(edges)
          or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in weights)):
        raise RecipeError("graph.weights", "weights must be one finite number per edge", _GRAPH_HINT)
    return n, edges, [float(x) for x in weights]


def build(recipe, graph, p: int) -> Circuit:
    """The circuit of a recipe on a graph with p layers."""
    canon = validate(recipe)
    if isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= MAX_P:
        raise RecipeError("p", f"p must be a whole number of layers from 1 to {MAX_P}, got {p!r}",
                          "pass p as an integer, e.g. 2")
    n, edges, weights = graph_of(graph)
    c = Circuit(n)

    def run(steps, layer):
        for s in steps:
            lin = parse_angle(s["angle"]) if "angle" in s else None
            if s["on"] == "nodes":
                for v in range(n):
                    c.append(s["gate"], [v], [angle_value(lin, 1.0, layer, None, v)] if lin is not None else [])
            else:
                for e, (a, b) in enumerate(edges):
                    c.append(s["gate"], [a, b],
                             [angle_value(lin, weights[e], layer, e, None)] if lin is not None else [])

    run(canon["init"], None)
    for layer in range(1, p + 1):
        run(canon["layer"], layer)
    run(canon["final"], None)
    return c



def encodes_assignment(recipe, p: int = 1) -> bool:
    """True when the node steps alone can put each qubit, on its own, into |0> or |1>.

    The optimiser can then write a cut into the parameters with no help from the edge steps
    (e.g. a final per-node ry turns each |+> into a basis state), so the recipe scores the best
    cut on every instance and its ratio says nothing about the circuit. Checked on one qubit
    with the edge steps left out, at p layers (at most 3): an rz then an rx per node can do it at
    p = 2 but not at p = 1. Without a per-node ({v}) angle in a node step, every qubit moves the
    same way and no assignment can be written."""
    canon = validate(recipe)
    if not any("{v}" in s.get("angle", "") for sec in SECTIONS for s in canon[sec] if s["on"] == "nodes"):
        return False
    ops = build(canon, {"n": 1}, min(p, 3)).ops  # more layers reach more; capped to bound the search
    names = sorted({x.name for o in ops for x in o.params if isinstance(x, Param)})
    rng = np.random.default_rng(0)
    grid = np.linspace(0.0, 4 * np.pi, 97)[:-1]  # every angle is 4*pi-periodic in a gate

    def p0(binding, size):
        psi = np.zeros((size, 2), complex)
        psi[:, 0] = 1.0
        for o in ops:
            m = o.matrix(binding)
            psi = psi @ m.T if m.ndim == 2 else np.einsum("bij,bj->bi", m, psi)
        return np.abs(psi[:, 0]) ** 2

    def reaches(target) -> bool:  # target 1: |0>, 0: |1>; random starts, then sweeps of one angle at a time
        n = 512
        starts = {k: rng.uniform(0.0, 4 * np.pi, n) for k in names}
        fid = 1 - np.abs(target - p0(starts, n))
        for i in np.argsort(fid)[-6:]:  # the six best starts
            best = {k: v[i] for k, v in starts.items()}
            for _ in range(10):
                for k in names:
                    trial = {**{j: np.full(len(grid), v) for j, v in best.items()}, k: grid}
                    f = 1 - np.abs(target - p0(trial, len(grid)))
                    best[k] = grid[int(np.argmax(f))]
            if 1 - abs(target - p0({k: np.array([v]) for k, v in best.items()}, 1)[0]) > 1 - 1e-6:
                return True
        return False

    return reaches(1) and reaches(0)
