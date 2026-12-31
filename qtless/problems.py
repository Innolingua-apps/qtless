"""Named observables: build a PauliSum from a problem spec."""
from __future__ import annotations

from .pauli import PauliSum

PROBLEM_KINDS = {
    "maxcut": "{\"maxcut\": [[a, b], ...]}: C = sum Z_a Z_b over the edges, so the expected cut is (|E| - <C>) / 2",
    "ising": "{\"ising\": {\"edges\": [[a, b], ...], \"J\": 1.0, \"h\": 0.5}}: H = -J sum Z_a Z_b - h sum X_i over the nodes",
    "magnetization": "{\"magnetization\": n}: (1/n) sum_i Z_i over qubits 0..n-1",
}


def observable(spec) -> PauliSum:
    """Build the observable of a one-key spec; ValueError says what is wrong."""
    if not isinstance(spec, dict) or len(spec) != 1 or next(iter(spec)) not in PROBLEM_KINDS:
        raise ValueError("a problem spec is one of: " + "; ".join(PROBLEM_KINDS.values()))
    kind, arg = next(iter(spec.items()))
    try:
        if kind == "maxcut":
            return PauliSum([(1.0, {_q(a): "Z", _q(b): "Z"}) for a, b in _edges(arg)])
        if kind == "magnetization":
            n = _q(arg)
            if n < 1:
                raise ValueError("magnetization needs n >= 1")
            return PauliSum([(1.0 / n, {i: "Z"}) for i in range(n)])
        edges = _edges(arg["edges"])
        J, h = float(arg.get("J", 1.0)), float(arg.get("h", 0.0))
        terms = [(-J, {a: "Z", b: "Z"}) for a, b in edges]
        terms += [(-h, {i: "X"}) for i in sorted({q for e in edges for q in e})] if h else []
        return PauliSum(terms)
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"bad {kind} spec ({e!r}); expected " + PROBLEM_KINDS[kind]) from None


def _q(x) -> int:
    if isinstance(x, bool) or int(x) != x or x < 0:
        raise ValueError(f"{x!r} is not a qubit index or count")
    return int(x)


def _edges(edges) -> list[tuple[int, int]]:
    out = []
    for e in edges:
        if len(e) != 2 or _q(e[0]) == _q(e[1]):
            raise ValueError(f"edge {list(e)!r} is not two different nodes")
        out.append((_q(e[0]), _q(e[1])))
    if not out:
        raise ValueError("no edges")
    return out


def to_text(obs: PauliSum) -> str:
    """The Pauli-sum text PauliSum.parse reads back exactly."""
    return " ".join(f"{'-' if c < 0 else '+'} {abs(c)!r} " + " ".join(f"{p}{q}" for q, p in sorted(ps.items()))
                    for c, ps in obs.terms).lstrip("+ ").strip()
